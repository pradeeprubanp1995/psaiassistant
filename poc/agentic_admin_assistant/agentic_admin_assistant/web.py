import argparse
import json
import logging
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

from .agent import AgentError, AnthropicMessagesClient, run_agent


MAX_BODY_BYTES = 16_384
MAX_QUESTION_LENGTH = 2_000
WEB_DIR = Path(__file__).resolve().parent.parent / "web"
STATIC_FILES = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/styles.css": ("styles.css", "text/css; charset=utf-8"),
}
logger = logging.getLogger(__name__)


def create_handler(client_factory=None):
    if client_factory is None:
        client_factory = AnthropicMessagesClient.from_environment

    class RequestHandler(BaseHTTPRequestHandler):
        def _send(self, status: HTTPStatus, body: bytes, content_type: str) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header(
                "Content-Security-Policy",
                "default-src 'self'; style-src 'self'; script-src 'self'; "
                "connect-src 'self'; frame-ancestors 'none'",
            )
            self.end_headers()
            self.wfile.write(body)

        def _send_json(self, status: HTTPStatus, payload: dict) -> None:
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self._send(status, body, "application/json; charset=utf-8")

        def do_GET(self) -> None:
            path = urlsplit(self.path).path
            if path == "/health":
                self._send_json(HTTPStatus.OK, {"status": "ok"})
                return

            asset = STATIC_FILES.get(path)
            if asset is None:
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "Not found"})
                return
            filename, content_type = asset
            try:
                body = (WEB_DIR / filename).read_bytes()
            except OSError:
                logger.exception("Could not read POC web asset: %s", filename)
                self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": "Page asset unavailable"})
                return
            self._send(HTTPStatus.OK, body, content_type)

        def do_POST(self) -> None:
            if urlsplit(self.path).path != "/api/query":
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "Not found"})
                return
            if self.headers.get_content_type() != "application/json":
                self._send_json(HTTPStatus.UNSUPPORTED_MEDIA_TYPE, {"error": "Send a JSON request"})
                return

            try:
                content_length = int(self.headers.get("Content-Length", ""))
            except ValueError:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Invalid Content-Length"})
                return
            if content_length < 1:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Request body is required"})
                return
            if content_length > MAX_BODY_BYTES:
                self._send_json(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, {"error": "Request body is too large"})
                self.close_connection = True
                return

            try:
                payload = json.loads(self.rfile.read(content_length).decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Request body must be valid JSON"})
                return
            if not isinstance(payload, dict) or not isinstance(payload.get("question"), str):
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": "question must be a string"})
                return

            question = payload["question"].strip()
            if not question:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Question cannot be blank"})
                return
            if len(question) > MAX_QUESTION_LENGTH:
                self._send_json(
                    HTTPStatus.BAD_REQUEST,
                    {"error": f"Question must be at most {MAX_QUESTION_LENGTH} characters"},
                )
                return

            try:
                result = run_agent(client_factory(), question)
            except ValueError:
                self._send_json(
                    HTTPStatus.SERVICE_UNAVAILABLE,
                    {"error": "Set ANTHROPIC_API_KEY and ANTHROPIC_MODEL on the server before asking a question."},
                )
                return
            except AgentError as error:
                self._send_json(HTTPStatus.BAD_GATEWAY, {"error": str(error)})
                return

            self._send_json(HTTPStatus.OK, result)

        def log_message(self, format_string: str, *args) -> None:
            logger.info("%s - %s", self.address_string(), format_string % args)

    return RequestHandler


def create_server(host: str = "127.0.0.1", port: int = 8765, client_factory=None):
    server = ThreadingHTTPServer((host, port), create_handler(client_factory))
    server.daemon_threads = True
    return server


def main() -> int:
    parser = argparse.ArgumentParser(description="Run the local read-only admin assistant web POC.")
    parser.add_argument("--port", type=int, default=8765, help="Local port to serve on (default: 8765)")
    args = parser.parse_args()

    try:
        server = create_server(port=args.port)
    except OSError as error:
        parser.error(f"Could not start the local server: {error}")

    try:
        print(f"Agentic Admin Assistant POC: http://127.0.0.1:{server.server_port}")
        print("Press Ctrl+C to stop.")
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping POC server.")
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
