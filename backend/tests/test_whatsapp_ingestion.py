import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import main, service
from app.db import Base, get_db
from app.models import Customer, Enquiry, Message


class WhatsAppWebhookTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(main.app)
        self.signature_setting = patch.object(main.s, "wa_app_secret", "")
        self.signature_setting.start()
        self.delay = patch.object(main.process_incoming, "delay")
        self.delay_mock = self.delay.start()

    def tearDown(self):
        self.delay.stop()
        self.signature_setting.stop()

    def test_text_message_is_queued_with_provider_id(self):
        payload = {
            "entry": [{
                "changes": [{
                    "value": {
                        "contacts": [{"wa_id": "123", "profile": {"name": "Customer"}}],
                        "messages": [{
                            "id": "wamid.text-1",
                            "from": "123",
                            "type": "text",
                            "text": {"body": "Hello"},
                        }],
                    }
                }]
            }]
        }

        response = self.client.post("/webhook/whatsapp", json=payload)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"ok": True, "queued": 1})
        self.delay_mock.assert_called_once_with("123", "Customer", "Hello", "wamid.text-1", False)

    def test_media_message_is_queued_for_human_follow_up(self):
        payload = {
            "entry": [{
                "changes": [{
                    "value": {
                        "messages": [{
                            "id": "wamid.image-1",
                            "from": "123",
                            "type": "image",
                            "image": {"caption": "Please check this"},
                        }]
                    }
                }]
            }]
        }

        response = self.client.post("/webhook/whatsapp", json=payload)

        self.assertEqual(response.status_code, 200)
        self.delay_mock.assert_called_once_with(
            "123",
            "",
            "[WhatsApp image message received; review it in WhatsApp.]\nCaption: Please check this",
            "wamid.image-1",
            True,
        )

    def test_malformed_and_incomplete_payloads_are_rejected(self):
        self.assertEqual(
            self.client.post("/webhook/whatsapp", content=b"{invalid").status_code,
            400,
        )
        self.assertEqual(
            self.client.post("/webhook/whatsapp", content=b"\xff").status_code,
            400,
        )
        response = self.client.post(
            "/webhook/whatsapp",
            json={"entry": [{"changes": [{"value": {"messages": [{"from": "123"}]}}]}]},
        )
        self.assertEqual(response.status_code, 400)
        self.delay_mock.assert_not_called()


class InboundDeduplicationTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        Base.metadata.create_all(self.engine)
        self.session_factory = sessionmaker(self.engine, expire_on_commit=False)

    def tearDown(self):
        Base.metadata.drop_all(self.engine)
        self.engine.dispose()

    def test_duplicate_provider_id_is_processed_once(self):
        with self.session_factory() as db:
            with patch.object(service.rag, "search", return_value=[]), \
                    patch.object(service, "free_slots", return_value=[]), \
                    patch.object(service, "chat", return_value='{"reply":"Hello","action":null}') as chat:
                first_reply = service.handle_message(
                    db, "123", "Customer", "Hello", provider_message_id="wamid.duplicate"
                )
                duplicate_reply = service.handle_message(
                    db, "123", "Customer", "Hello", provider_message_id="wamid.duplicate"
                )

            self.assertEqual(first_reply, "Hello")
            self.assertIsNone(duplicate_reply)
            self.assertEqual(chat.call_count, 1)
            self.assertEqual(
                db.scalar(select(Message.id).where(
                    Message.provider_message_id == "wamid.duplicate"
                )),
                1,
            )

    def test_non_text_message_creates_human_follow_up_without_ai(self):
        with self.session_factory() as db:
            with patch.object(service, "chat") as chat:
                reply = service.handle_message(
                    db,
                    "123",
                    "Customer",
                    "[WhatsApp audio message received; review it in WhatsApp.]",
                    provider_message_id="wamid.audio-1",
                    force_handoff=True,
                )

            enquiry = db.scalar(select(Enquiry))
            message = db.scalar(select(Message))
            self.assertIsNone(reply)
            self.assertEqual(enquiry.status, "needs_human")
            self.assertEqual(message.provider_message_id, "wamid.audio-1")
            chat.assert_not_called()


if __name__ == "__main__":
    unittest.main()
