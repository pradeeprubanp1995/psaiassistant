import json, re
from datetime import datetime, timedelta
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from . import rag
from .ai import chat
from .config import settings as s
from .models import Appointment, Customer, Enquiry, Followup, Message

def free_slots(db, day: datetime) -> list[str]:
    d0 = day.replace(hour=0, minute=0, second=0, microsecond=0)
    taken = {a.start for a in db.scalars(select(Appointment).where(
        Appointment.start >= d0, Appointment.start < d0 + timedelta(days=1), Appointment.status == "booked"))}
    out, t = [], d0.replace(hour=s.open_hour)
    while t < d0.replace(hour=s.close_hour):
        if t not in taken and t > datetime.now():
            out.append(t.strftime("%H:%M"))
        t += timedelta(minutes=s.slot_minutes)
    return out

SYSTEM = """You are the WhatsApp assistant of "{biz}". Customers write in Tamil, English or mixed Tamil-English (Tanglish, incl. Roman-script Tamil). Reply in the customer's language/style, briefly and politely.
Answer ONLY from the CONTEXT and SLOTS below; if unknown, say the team will call back. Never invent prices.
Working hours: {oh}:00-{ch}:00. Now: {now}.
CONTEXT:
{ctx}
FREE SLOTS (next 3 days):
{slots}
Output ONLY JSON: {{"reply": "...", "action": null or {{"type":"book","service":"...","date":"YYYY-MM-DD","time":"HH:MM"}}}}.
Use action "book" only after the customer confirmed a specific free slot.
If the answer is not available in CONTEXT, or the customer needs staff help, set action to {{"type":"handoff"}} and say a team member will follow up."""


def handle_message(
    db,
    phone: str,
    name: str,
    text: str,
    provider_message_id: str | None = None,
    force_handoff: bool = False,
) -> str | None:
    if provider_message_id and db.scalar(
        select(Message.id).where(Message.provider_message_id == provider_message_id)
    ) is not None:
        return None

    cust = db.scalar(select(Customer).where(Customer.phone == phone))
    if not cust:
        cust = Customer(phone=phone, name=name); db.add(cust); db.flush()
    now = datetime.now()
    enquiry = db.scalar(select(Enquiry).where(
        Enquiry.customer_id == cust.id, Enquiry.status != "closed"
    ).order_by(Enquiry.created_at.desc()))
    if not enquiry:
        enquiry = Enquiry(customer_id=cust.id)
        db.add(enquiry)
        db.flush()
    enquiry.last_message_at = now
    if force_handoff:
        enquiry.status = "needs_human"
    db.add(Message(
        customer_id=cust.id,
        enquiry_id=enquiry.id,
        provider_message_id=provider_message_id,
        role="user",
        text=text,
    ))
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        if provider_message_id and db.scalar(
            select(Message.id).where(Message.provider_message_id == provider_message_id)
        ) is not None:
            return None
        raise
    if force_handoff or enquiry.status == "needs_human":
        return None

    hist = db.scalars(select(Message).where(
        Message.enquiry_id == enquiry.id
    ).order_by(Message.id.desc()).limit(8)).all()[::-1]
    slots = "\n".join(f"{(now + timedelta(days=i)).date()}: {', '.join(free_slots(db, now + timedelta(days=i))) or 'none'}" for i in range(3))
    system = SYSTEM.format(biz=s.business_name, oh=s.open_hour, ch=s.close_hour, now=now.strftime("%Y-%m-%d %H:%M %A"),
                           ctx="\n---\n".join(rag.search(db, text)) or "(none)", slots=slots)
    raw = chat(system, [{"role": "assistant" if m.role == "agent" else m.role, "content": m.text} for m in hist])
    try:
        data = json.loads(re.search(r"\{.*\}", raw, re.S).group(0))
    except Exception:
        data = {"reply": raw, "action": None}
    reply, act = data.get("reply", ""), data.get("action")
    if isinstance(act, dict) and act.get("type") == "handoff":
        enquiry.status = "needs_human"
    elif isinstance(act, dict) and act.get("type") == "book":
        try:
            start = datetime.fromisoformat(f"{act['date']}T{act['time']}")
            if act["time"] in free_slots(db, start):
                db.add(Appointment(customer_id=cust.id, service=act.get("service", ""), start=start))
                db.add(Followup(customer_id=cust.id, kind="appointment", due_at=start - timedelta(hours=24),
                                message=f"Reminder: your appointment at {s.business_name} is on {start:%d %b, %I:%M %p}."))
            else:
                reply += "\n(That slot is no longer free — please pick another.)"
        except Exception:
            pass
    enquiry.last_message_at = datetime.now()
    db.add(Message(customer_id=cust.id, enquiry_id=enquiry.id, role="assistant", text=reply)); db.commit()
    return reply
