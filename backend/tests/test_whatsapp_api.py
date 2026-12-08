import unittest
from unittest.mock import Mock, patch

from app.wa import send_whatsapp


class WhatsAppApiTests(unittest.TestCase):
    @patch("app.wa.httpx.post")
    def test_sends_through_current_graph_api_version(self, post):
        response = Mock()
        post.return_value = response
        with patch("app.wa.s.wa_token", "test-token"), \
                patch("app.wa.s.wa_phone_id", "123456789"):
            sent = send_whatsapp("15551234567", "Hello")

        self.assertTrue(sent)
        post.assert_called_once_with(
            "https://graph.facebook.com/v27.0/123456789/messages",
            timeout=30,
            headers={"Authorization": "Bearer test-token"},
            json={
                "messaging_product": "whatsapp",
                "to": "15551234567",
                "type": "text",
                "text": {"body": "Hello"},
            },
        )
        response.raise_for_status.assert_called_once_with()


if __name__ == "__main__":
    unittest.main()
