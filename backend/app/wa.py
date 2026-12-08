import logging
import httpx
from .config import settings as s


logger = logging.getLogger(__name__)
GRAPH_API_VERSION = "v27.0"


def send_whatsapp(phone: str, text: str) -> bool:
    if not (s.wa_token and s.wa_phone_id):
        logger.warning("WhatsApp is not configured; outbound message was not sent")
        return False
    response = httpx.post(
        f"https://graph.facebook.com/{GRAPH_API_VERSION}/{s.wa_phone_id}/messages",
        timeout=30,
        headers={"Authorization": f"Bearer {s.wa_token}"},
        json={"messaging_product": "whatsapp", "to": phone, "type": "text", "text": {"body": text}},
    )
    response.raise_for_status()
    return True
