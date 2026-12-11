import hashlib
import hmac
import os
import unittest
from unittest.mock import patch

from pydantic import ValidationError
from fastapi.testclient import TestClient

from app.config import Settings
from app import main
from app.main import _verify_wa_signature


class ProductionSettingsTests(unittest.TestCase):
    def test_development_defaults_remain_available(self):
        with patch.dict(os.environ, {}, clear=True):
            settings = Settings(_env_file=None)
        self.assertEqual(settings.app_env, "development")

    def test_production_rejects_weak_or_missing_secrets(self):
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(ValidationError):
                Settings(_env_file=None, app_env="production")

    def test_production_accepts_complete_configuration(self):
        with patch.dict(os.environ, {}, clear=True):
            settings = Settings(
                _env_file=None,
                app_env="production",
                database_url="postgresql+psycopg://psaassistant:pppppppppppppppppppppppp@db:5432/psaassistant",
                postgres_password="p" * 24,
                admin_api_key="a" * 32,
                admin_password="p" * 12,
                wa_verify_token="v" * 32,
                wa_app_secret="s" * 32,
                wa_token="whatsapp-token",
                wa_phone_id="phone-id",
                admin_phone="+919876543210",
            )
        self.assertEqual(settings.app_env, "production")

    def test_production_rejects_database_credential_mismatch(self):
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(ValidationError):
                Settings(
                    _env_file=None,
                    app_env="production",
                    database_url="postgresql+psycopg://psaassistant:wrong-password@db:5432/psaassistant",
                    postgres_password="p" * 24,
                    admin_api_key="a" * 32,
                    admin_password="p" * 12,
                    wa_verify_token="v" * 32,
                    wa_app_secret="s" * 32,
                    wa_token="whatsapp-token",
                    wa_phone_id="phone-id",
                    admin_phone="+919876543210",
                )


class WebhookSignatureTests(unittest.TestCase):
    def test_production_rejects_missing_webhook_secret(self):
        with patch("app.main.s.app_env", "production"), patch("app.main.s.wa_app_secret", ""):
            self.assertFalse(_verify_wa_signature(b"payload", None))

    def test_valid_signature_is_accepted(self):
        secret = "app-secret"
        payload = b"payload"
        signature = hmac.new(secret.encode(), payload, hashlib.sha256).hexdigest()
        with patch("app.main.s.app_env", "production"), patch("app.main.s.wa_app_secret", secret):
            self.assertTrue(_verify_wa_signature(payload, f"sha256={signature}"))

    def test_webhook_verification_token_is_checked(self):
        client = TestClient(main.app)
        with patch("app.main.s.wa_verify_token", "verify-this-token"):
            response = client.get(
                "/webhook/whatsapp",
                params={"hub.verify_token": "verify-this-token", "hub.challenge": "123"},
            )
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json(), 123)
            rejected = client.get(
                "/webhook/whatsapp",
                params={"hub.verify_token": "incorrect", "hub.challenge": "123"},
            )
            self.assertEqual(rejected.status_code, 403)

    def test_security_headers_are_applied(self):
        client = TestClient(main.app)
        response = client.get("/health")
        self.assertEqual(response.headers["x-content-type-options"], "nosniff")
        self.assertEqual(response.headers["x-frame-options"], "DENY")
        self.assertIn("default-src 'self'", response.headers["content-security-policy"])


if __name__ == "__main__":
    unittest.main()
