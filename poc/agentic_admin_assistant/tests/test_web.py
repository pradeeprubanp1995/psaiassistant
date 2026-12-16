import json
import threading
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from unittest.mock import ANY, patch

from agentic_admin_assistant.web import create_server


class WebServerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = create_server(port=0, client_factory=lambda: object())
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.base_url = f"http://127.0.0.1:{cls.server.server_port}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=2)

    def test_serves_browser_page_with_security_headers(self):
        with urlopen(self.base_url, timeout=2) as response:
            page = response.read().decode("utf-8")

        self.assertIn("Operations assistant", page)
        self.assertIn("Read-only", page)
        self.assertIn("default-src 'self'", response.headers["Content-Security-Policy"])

    def test_query_returns_agent_answer_and_evidence(self):
        expected = {
            "answer": "SYN-101 is low.",
            "evidence": [{"tool": "list_low_stock", "result": {"count": 1}}],
        }
        with patch("agentic_admin_assistant.web.run_agent", return_value=expected) as run_agent:
            response = self._post({"question": "Which items are low?"})

        self.assertEqual(response, expected)
        run_agent.assert_called_once_with(ANY, "Which items are low?")

    def test_blank_question_is_rejected(self):
        with self.assertRaises(HTTPError) as context:
            self._post({"question": "   "})

        self.assertEqual(context.exception.code, 400)
        self.assertIn("cannot be blank", context.exception.read().decode("utf-8"))

    def test_invalid_request_body_is_rejected(self):
        request = Request(
            f"{self.base_url}/api/query",
            data=b"not json",
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with self.assertRaises(HTTPError) as context:
            urlopen(request, timeout=2)

        self.assertEqual(context.exception.code, 400)

    def test_missing_server_credentials_is_reported(self):
        def missing_client():
            raise ValueError("missing configuration")

        server = create_server(
            port=0,
            client_factory=missing_client,
        )
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with self.assertRaises(HTTPError) as context:
                self._post({"question": "What needs attention?"}, server.server_port)
            self.assertEqual(context.exception.code, 503)
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=2)

    def _post(self, payload, port=None):
        request = Request(
            f"http://127.0.0.1:{port or self.server.server_port}/api/query",
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urlopen(request, timeout=2) as response:
            return json.loads(response.read().decode("utf-8"))


if __name__ == "__main__":
    unittest.main()
