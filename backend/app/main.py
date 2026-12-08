import hashlib
import hmac
import json
import logging
from datetime import datetime, timedelta
from typing import Literal
import httpx
from fastapi import Depends, FastAPI, File, Header, HTTPException, Query, Request, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import selectinload
from . import rag
from .config import settings as s
from .db import get_db
from .models import Appointment, Customer, Document, Enquiry, Followup, Message
from .service import free_slots
from .tasks import process_incoming
from .wa import send_whatsapp


logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
app = FastAPI(title="psAIAssistant")

def admin(x_api_key: str = Header("")):
    if not x_api_key or not hmac.compare_digest(
        x_api_key.encode("utf-8"), s.admin_api_key.encode("utf-8")
    ):
        raise HTTPException(401, "Invalid API key")

@app.get("/health")
def health(): return {"ok": True}

# ---- WhatsApp Cloud API webhook ----
@app.get("/webhook/whatsapp")
def verify(request: Request):
    q = request.query_params
    provided_token = q.get("hub.verify_token")
    if provided_token and hmac.compare_digest(
        provided_token.encode("utf-8"), s.wa_verify_token.encode("utf-8")
    ):
        return int(q.get("hub.challenge", 0))
    raise HTTPException(403)

def _verify_wa_signature(raw: bytes, signature: str | None) -> bool:
    """Verify Meta's X-Hub-Signature-256 header so only genuine WhatsApp
    requests are processed. If WA_APP_SECRET isn't configured, verification
    is skipped (logged once) — fine for local testing, NOT fine for a
    public server, since anyone could then forge incoming messages."""
    if not s.wa_app_secret:
        if s.app_env.strip().lower() in {"prod", "production"}:
            return False
        logging.warning("WA_APP_SECRET not set — webhook signature NOT verified. Set it before going live.")
        return True
    if not signature or not signature.startswith("sha256="):
        return False
    expected = hmac.new(s.wa_app_secret.encode(), raw, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature.removeprefix("sha256="))

@app.post("/webhook/whatsapp")
async def incoming(request: Request, x_hub_signature_256: str = Header(None)):
    raw = await request.body()
    if not _verify_wa_signature(raw, x_hub_signature_256):
        raise HTTPException(403, "Invalid webhook signature")
    try:
        body = json.loads(raw)
    except (json.JSONDecodeError, UnicodeDecodeError) as error:
        raise HTTPException(400, "Invalid JSON payload") from error
    if not isinstance(body, dict):
        raise HTTPException(400, "Webhook payload must be a JSON object")

    entries = body.get("entry", [])
    if not isinstance(entries, list):
        raise HTTPException(400, "Webhook entry must be a list")
    queued = 0
    for entry in entries:
        if not isinstance(entry, dict):
            raise HTTPException(400, "Webhook entry must be an object")
        changes = entry.get("changes", [])
        if not isinstance(changes, list):
            raise HTTPException(400, "Webhook changes must be a list")
        for change in changes:
            if not isinstance(change, dict):
                raise HTTPException(400, "Webhook change must be an object")
            value = change.get("value", {})
            if not isinstance(value, dict):
                raise HTTPException(400, "Webhook value must be an object")

            contacts = value.get("contacts", [])
            if not isinstance(contacts, list):
                raise HTTPException(400, "Webhook contacts must be a list")
            names = {}
            for contact in contacts:
                if not isinstance(contact, dict) or not isinstance(contact.get("wa_id"), str):
                    raise HTTPException(400, "Webhook contact is invalid")
                profile = contact.get("profile", {})
                if not isinstance(profile, dict):
                    raise HTTPException(400, "Webhook contact profile is invalid")
                name = profile.get("name", "")
                if not isinstance(name, str):
                    raise HTTPException(400, "Webhook contact name is invalid")
                names[contact["wa_id"]] = name

            messages = value.get("messages", [])
            if not isinstance(messages, list):
                raise HTTPException(400, "Webhook messages must be a list")
            for message in messages:
                if not isinstance(message, dict):
                    raise HTTPException(400, "Webhook message must be an object")
                phone = message.get("from")
                message_id = message.get("id")
                message_type = message.get("type")
                if not all(isinstance(item, str) and item for item in (phone, message_id, message_type)):
                    raise HTTPException(400, "Webhook message is missing required fields")

                if message_type == "text":
                    text_payload = message.get("text")
                    if not isinstance(text_payload, dict) or not isinstance(text_payload.get("body"), str):
                        raise HTTPException(400, "Webhook text message is invalid")
                    text = text_payload["body"]
                    force_handoff = False
                else:
                    media_payload = message.get(message_type, {})
                    caption = media_payload.get("caption", "") if isinstance(media_payload, dict) else ""
                    if not isinstance(caption, str):
                        raise HTTPException(400, "Webhook media caption is invalid")
                    text = f"[WhatsApp {message_type} message received; review it in WhatsApp.]"
                    if caption:
                        text += f"\nCaption: {caption}"
                    force_handoff = True

                process_incoming.delay(
                    phone,
                    names.get(phone, ""),
                    text,
                    message_id,
                    force_handoff,
                )
                queued += 1
    return {"ok": True, "queued": queued}

# ---- Dashboard API ----
@app.get("/api/stats", dependencies=[Depends(admin)])
def stats(db=Depends(get_db)):
    day = datetime.now() - timedelta(days=1)
    now = datetime.now()
    n = lambda q: db.scalar(q) or 0
    total_enquiries = n(select(func.count(Enquiry.id)))
    converted_enquiries = n(select(func.count(Enquiry.id)).where(Enquiry.status == "converted"))
    return {
        "customers": n(select(func.count(Customer.id))),
        "enquiries_24h": n(select(func.count(Message.id)).where(
            Message.role == "user", Message.created_at >= day
        )),
        "upcoming_appointments": n(select(func.count(Appointment.id)).where(
            Appointment.start >= now, Appointment.status == "booked"
        )),
        "pending_followups": n(select(func.count(Followup.id)).where(Followup.sent == False)),  # noqa: E712
        "overdue_followups": n(select(func.count(Followup.id)).where(
            Followup.sent == False, Followup.due_at <= now
        )),  # noqa: E712
        "new_enquiries": n(select(func.count(Enquiry.id)).where(Enquiry.status == "new")),
        "human_pending": n(select(func.count(Enquiry.id)).where(Enquiry.status == "needs_human")),
        "converted_enquiries": converted_enquiries,
        "conversion_rate_percent": round(
            converted_enquiries * 100 / total_enquiries, 1
        ) if total_enquiries else 0,
        "documents": n(select(func.count(Document.id))),
    }


EnquiryStatus = Literal["new", "open", "needs_human", "follow_up", "converted", "closed"]


class EnquiryUpdate(BaseModel):
    status: EnquiryStatus | None = None
    assigned_to: str | None = Field(default=None, max_length=120)


class StaffReplyIn(BaseModel):
    text: str = Field(min_length=1, max_length=4096)


class EnquiryFollowupIn(BaseModel):
    kind: Literal["appointment", "service", "payment"] = "service"
    message: str = Field(min_length=1, max_length=4096)
    due_at: datetime


def _enquiry_summary(enquiry: Enquiry) -> dict:
    return {
        "id": enquiry.id,
        "customer_id": enquiry.customer_id,
        "phone": enquiry.customer.phone,
        "name": enquiry.customer.name,
        "status": enquiry.status,
        "assigned_to": enquiry.assigned_to,
        "created_at": enquiry.created_at,
        "updated_at": enquiry.updated_at,
        "last_message_at": enquiry.last_message_at,
    }


def _followup_summary(followup: Followup) -> dict:
    return {
        "id": followup.id,
        "kind": followup.kind,
        "message": followup.message,
        "due_at": followup.due_at,
        "sent": followup.sent,
    }


@app.get("/api/enquiries", dependencies=[Depends(admin)])
def list_enquiries(
    status: EnquiryStatus | None = None,
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    db=Depends(get_db),
):
    query = select(Enquiry).options(selectinload(Enquiry.customer))
    count_query = select(func.count(Enquiry.id))
    if status is not None:
        query = query.where(Enquiry.status == status)
        count_query = count_query.where(Enquiry.status == status)

    total = db.scalar(count_query) or 0
    rows = db.scalars(
        query.order_by(
            func.coalesce(Enquiry.last_message_at, Enquiry.created_at).desc(),
            Enquiry.id.desc(),
        ).offset(offset).limit(limit)
    ).all()
    return {
        "items": [_enquiry_summary(enquiry) for enquiry in rows],
        "total": total,
        "limit": limit,
        "offset": offset,
    }


@app.get("/api/enquiries/{enquiry_id}", dependencies=[Depends(admin)])
def get_enquiry(
    enquiry_id: int,
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    db=Depends(get_db),
):
    enquiry = db.scalar(
        select(Enquiry)
        .where(Enquiry.id == enquiry_id)
        .options(selectinload(Enquiry.customer))
    )
    if enquiry is None:
        raise HTTPException(404, "Enquiry not found")

    message_query = select(Message).where(Message.enquiry_id == enquiry_id)
    message_total = db.scalar(
        select(func.count(Message.id)).where(Message.enquiry_id == enquiry_id)
    ) or 0
    messages = db.scalars(
        message_query.order_by(Message.created_at, Message.id)
        .offset(offset)
        .limit(limit)
    ).all()
    followups = db.scalars(
        select(Followup)
        .where(Followup.enquiry_id == enquiry_id)
        .order_by(Followup.due_at, Followup.id)
        .limit(50)
    ).all()
    return {
        **_enquiry_summary(enquiry),
        "messages": [
            {"id": message.id, "role": message.role, "text": message.text, "at": message.created_at}
            for message in messages
        ],
        "followups": [_followup_summary(followup) for followup in followups],
        "message_total": message_total,
        "limit": limit,
        "offset": offset,
    }


@app.post("/api/enquiries/{enquiry_id}/followups", dependencies=[Depends(admin)])
def schedule_enquiry_followup(
    enquiry_id: int,
    followup: EnquiryFollowupIn,
    db=Depends(get_db),
):
    enquiry = db.scalar(
        select(Enquiry)
        .where(Enquiry.id == enquiry_id)
        .options(selectinload(Enquiry.customer))
    )
    if enquiry is None:
        raise HTTPException(404, "Enquiry not found")

    due_at = followup.due_at
    if due_at.tzinfo is not None:
        due_at = due_at.astimezone().replace(tzinfo=None)
    if due_at <= datetime.now():
        raise HTTPException(422, "Follow-up time must be in the future")

    scheduled = Followup(
        customer_id=enquiry.customer_id,
        enquiry_id=enquiry.id,
        kind=followup.kind,
        message=followup.message.strip(),
        due_at=due_at,
    )
    if not scheduled.message:
        raise HTTPException(422, "Follow-up message cannot be blank")
    db.add(scheduled)
    db.commit()
    db.refresh(scheduled)
    return _followup_summary(scheduled)


@app.patch("/api/enquiries/{enquiry_id}", dependencies=[Depends(admin)])
def update_enquiry(enquiry_id: int, update: EnquiryUpdate, db=Depends(get_db)):
    enquiry = db.scalar(
        select(Enquiry)
        .where(Enquiry.id == enquiry_id)
        .options(selectinload(Enquiry.customer))
    )
    if enquiry is None:
        raise HTTPException(404, "Enquiry not found")

    changes = update.model_dump(exclude_unset=True)
    if not changes:
        raise HTTPException(422, "Provide a status or assignee to update")
    if "status" in changes:
        if changes["status"] is None:
            raise HTTPException(422, "Status cannot be null")
        enquiry.status = changes["status"]
    if "assigned_to" in changes:
        enquiry.assigned_to = (changes["assigned_to"] or "").strip()

    db.commit()
    return _enquiry_summary(enquiry)


@app.post("/api/enquiries/{enquiry_id}/reply", dependencies=[Depends(admin)])
def reply_to_enquiry(enquiry_id: int, reply: StaffReplyIn, db=Depends(get_db)):
    enquiry = db.scalar(
        select(Enquiry)
        .where(Enquiry.id == enquiry_id)
        .options(selectinload(Enquiry.customer))
    )
    if enquiry is None:
        raise HTTPException(404, "Enquiry not found")
    if enquiry.status != "needs_human":
        raise HTTPException(409, "Enquiry must be assigned to human support before replying")

    text = reply.text.strip()
    if not text:
        raise HTTPException(422, "Reply cannot be blank")
    try:
        sent = send_whatsapp(enquiry.customer.phone, text)
    except httpx.HTTPStatusError as error:
        try:
            response_data = error.response.json()
        except ValueError:
            response_data = {}
        meta_error = response_data.get("error", {}) if isinstance(response_data, dict) else {}
        error_code = meta_error.get("code") if isinstance(meta_error, dict) else None
        logging.warning(
            "WhatsApp reply delivery failed for enquiry %s: HTTP %s, Meta error code %s",
            enquiry_id,
            error.response.status_code,
            error_code or "unavailable",
        )
        raise HTTPException(502, "WhatsApp reply could not be sent") from error
    except httpx.HTTPError as error:
        logging.warning(
            "WhatsApp reply delivery failed for enquiry %s due to %s",
            enquiry_id,
            type(error).__name__,
        )
        raise HTTPException(502, "WhatsApp reply could not be sent") from error
    if not sent:
        raise HTTPException(503, "WhatsApp is not configured; reply was not sent")

    message = Message(
        customer_id=enquiry.customer_id,
        enquiry_id=enquiry.id,
        role="agent",
        text=text,
    )
    enquiry.last_message_at = datetime.now()
    db.add(message)
    db.commit()
    db.refresh(message)
    return {"id": message.id, "role": message.role, "text": message.text, "at": message.created_at}


@app.get("/api/appointments", dependencies=[Depends(admin)])
def appointments(db=Depends(get_db)):
    rows = db.scalars(select(Appointment).order_by(Appointment.start.desc()).limit(50))
    return [{"id": a.id, "phone": a.customer.phone, "name": a.customer.name, "service": a.service, "start": a.start, "status": a.status} for a in rows]

@app.delete("/api/appointments/{aid}", dependencies=[Depends(admin)])
def cancel(aid: int, db=Depends(get_db)):
    a = db.get(Appointment, aid) or (_ for _ in ()).throw(HTTPException(404))
    a.status = "cancelled"; db.commit(); return {"ok": True}

@app.get("/api/slots", dependencies=[Depends(admin)])
def slots(date: str, db=Depends(get_db)):
    return free_slots(db, datetime.fromisoformat(date))

@app.get("/api/messages", dependencies=[Depends(admin)])
def messages(db=Depends(get_db)):
    rows = db.scalars(select(Message).order_by(Message.id.desc()).limit(50))
    return [{"phone": m.customer.phone, "role": m.role, "text": m.text, "at": m.created_at} for m in rows]

class FollowupIn(BaseModel):
    phone: str
    kind: str = "service"
    message: str
    due_at: datetime

@app.post("/api/followups", dependencies=[Depends(admin)])
def add_followup(f: FollowupIn, db=Depends(get_db)):
    c = db.scalar(select(Customer).where(Customer.phone == f.phone)) or Customer(phone=f.phone)
    db.add(c); db.flush()
    db.add(Followup(customer_id=c.id, kind=f.kind, message=f.message, due_at=f.due_at)); db.commit()
    return {"ok": True}

@app.get("/api/followups", dependencies=[Depends(admin)])
def followups(db=Depends(get_db)):
    rows = db.scalars(select(Followup).order_by(Followup.due_at.desc()).limit(50))
    return [{
        "phone": f.customer.phone,
        "enquiry_id": f.enquiry_id,
        "kind": f.kind,
        "message": f.message,
        "due_at": f.due_at,
        "sent": f.sent,
    } for f in rows]

@app.post("/api/documents", dependencies=[Depends(admin)])
async def upload(file: UploadFile = File(...), db=Depends(get_db)):
    return {"chunks": rag.ingest_pdf(db, file.filename, await file.read())}

class ChatIn(BaseModel):
    phone: str = "test"
    text: str

@app.post("/api/test-chat", dependencies=[Depends(admin)])
def test_chat(c: ChatIn, db=Depends(get_db)):
    from .service import handle_message
    reply = handle_message(db, c.phone, "Tester", c.text)
    return {"reply": reply or "This enquiry is waiting for a staff reply."}
