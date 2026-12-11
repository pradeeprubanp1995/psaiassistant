import logging
import smtplib
from email.message import EmailMessage

from .config import settings
from .models import NotificationDelivery
from .wa import send_whatsapp


logger = logging.getLogger(__name__)


def send_email(recipient: str, subject: str, body: str) -> bool:
    if not settings.email_enabled:
        logger.warning("Email is not configured; outbound message was not sent")
        return False
    if not (settings.smtp_host and settings.smtp_from):
        raise RuntimeError("SMTP host and sender are required")

    message = EmailMessage()
    message["Subject"] = subject
    message["From"] = settings.smtp_from
    message["To"] = recipient
    message.set_content(body)

    with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=30) as server:
        if settings.smtp_use_tls:
            server.starttls()
        if settings.smtp_username:
            server.login(settings.smtp_username, settings.smtp_password)
        server.send_message(message)
    return True


def queue_notification(
    db,
    *,
    channel: str,
    event: str,
    recipient: str,
    subject: str,
    body: str,
    user_id: int | None = None,
    related_entity_type: str = "",
    related_entity_id: str | int = "",
) -> NotificationDelivery | None:
    recipient = recipient.strip()
    if not recipient:
        return None
    delivery = NotificationDelivery(
        channel=channel,
        event=event,
        recipient=recipient,
        subject=subject,
        body=body,
        status="pending",
        user_id=user_id,
        related_entity_type=related_entity_type,
        related_entity_id=str(related_entity_id),
    )
    db.add(delivery)
    return delivery


def send_notification(delivery: NotificationDelivery) -> bool:
    if delivery.channel == "whatsapp":
        return send_whatsapp(delivery.recipient, delivery.body)
    if delivery.channel == "email":
        return send_email(delivery.recipient, delivery.subject, delivery.body)
    raise ValueError(f"Unsupported notification channel: {delivery.channel}")


def order_notification_text(event: str, order_id: int, status: str, total: float) -> tuple[str, str]:
    subject = f"Order #{order_id}: {status.title()}"
    messages = {
        "order_placed": (
            f"Your order #{order_id} has been placed for {total:.2f} INR. "
            "Stock is reserved while it is pending."
        ),
        "order_confirmed": (
            f"Your order #{order_id} has been confirmed for {total:.2f} INR."
        ),
        "order_packed": f"Your order #{order_id} has been packed and is ready for delivery.",
        "order_delivered": f"Your order #{order_id} has been delivered.",
        "order_cancelled": f"Your order #{order_id} has been cancelled.",
    }
    return subject, messages[event]


def low_stock_notification_text(
    sku: str,
    name: str,
    available: int,
    status: str,
) -> tuple[str, str]:
    subject = f"Stock alert: {sku} is {status.replace('_', ' ')}"
    body = (
        f"{sku} - {name} has {available} units available and is "
        f"{status.replace('_', ' ')}."
    )
    return subject, body
