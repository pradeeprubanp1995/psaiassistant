from datetime import datetime
from celery import Celery
from sqlalchemy import select
from .config import settings as s
from .db import SessionLocal
from .models import Followup, NotificationDelivery
from .notifications import send_notification
from .service import handle_message
from .wa import send_whatsapp

celery = Celery("psaassistant", broker=s.redis_url, backend=s.redis_url)
celery.conf.beat_schedule = {
    "followups": {"task": "app.tasks.send_due_followups", "schedule": 300.0},
    "notifications": {
        "task": "app.tasks.send_pending_notifications",
        "schedule": 60.0,
    },
}
celery.conf.timezone = "Asia/Kolkata"

@celery.task
def process_incoming(
    phone: str,
    name: str,
    text: str,
    provider_message_id: str | None = None,
    force_handoff: bool = False,
):
    with SessionLocal() as db:
        reply = handle_message(db, phone, name, text, provider_message_id, force_handoff)
        if reply is not None:
            send_whatsapp(phone, reply)

@celery.task
def send_due_followups():
    with SessionLocal() as db:
        for f in db.scalars(select(Followup).where(Followup.sent == False, Followup.due_at <= datetime.now())):  # noqa: E712
            if send_whatsapp(f.customer.phone, f.message):
                f.sent = True
        db.commit()


@celery.task
def send_pending_notifications():
    with SessionLocal() as db:
        deliveries = db.scalars(
            select(NotificationDelivery)
            .where(
                NotificationDelivery.status == "pending",
                NotificationDelivery.attempts < 3,
            )
            .order_by(NotificationDelivery.created_at)
            .limit(100)
        ).all()
        for delivery in deliveries:
            delivery.attempts += 1
            try:
                if send_notification(delivery):
                    delivery.status = "sent"
                    delivery.sent_at = datetime.now()
                    delivery.error = ""
                else:
                    delivery.status = "failed"
                    delivery.error = "Delivery channel is not configured"
            except Exception as error:
                delivery.status = "failed"
                delivery.error = str(error)[:2000]
        db.commit()
