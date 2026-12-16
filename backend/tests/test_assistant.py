import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import catalog, main
from app.ai import AIConfigurationError
from app.db import Base, get_db
from app.models import AssistantConversation, AssistantMessage, AuditLog, CatalogItem


class AssistantTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        Base.metadata.create_all(self.engine)
        self.session_factory = sessionmaker(self.engine, expire_on_commit=False)

        def override_get_db():
            with self.session_factory() as db:
                yield db

        self.previous_override = main.app.dependency_overrides.get(get_db)
        main.app.dependency_overrides[get_db] = override_get_db
        self.patches = [
            patch.object(main.s, "admin_username", "admin"),
            patch.object(main.s, "admin_password", "admin-password"),
            patch.object(main.s, "app_env", "development"),
        ]
        for setting_patch in self.patches:
            setting_patch.start()
        self.client = TestClient(main.app)

        with self.session_factory() as db:
            db.add(CatalogItem(
                kind="product",
                name="Filter",
                description="Replacement filter",
                price=500,
                stock_quantity=3,
                stock_unit="pieces",
                active=True,
            ))
            db.commit()

    def tearDown(self):
        if self.previous_override is None:
            main.app.dependency_overrides.pop(get_db, None)
        else:
            main.app.dependency_overrides[get_db] = self.previous_override
        for setting_patch in reversed(self.patches):
            setting_patch.stop()
        Base.metadata.drop_all(self.engine)
        self.engine.dispose()

    def _login_user(self):
        self.client.cookies.clear()
        registration = self.client.post(
            "/api/auth/register",
            json={"username": "assistant-user", "password": "strong-password"},
        )
        self.assertEqual(registration.status_code, 201)
        login = self.client.post(
            "/api/auth/login",
            json={
                "username": "assistant-user",
                "password": "strong-password",
                "role": "user",
            },
        )
        self.assertEqual(login.status_code, 200)

    def _login_admin(self):
        self.client.cookies.clear()
        login = self.client.post(
            "/api/auth/login",
            json={
                "username": "admin",
                "password": "admin-password",
                "role": "admin",
            },
        )
        self.assertEqual(login.status_code, 200)

    def test_user_chat_is_grounded_and_handoff_is_visible_to_admin(self):
        self._login_user()
        with patch.object(main.rag, "search", return_value=["Filter specification"]), \
                patch.object(
                    main,
                    "answer_erp_question",
                    return_value={"reply": "The filter costs 500.", "needs_human": False},
                ):
            answered = self.client.post(
                "/api/assistant/messages",
                json={"text": "What is the price?", "catalog_item_id": 1},
            )

        self.assertEqual(answered.status_code, 200)
        self.assertEqual(answered.json()["message"]["text"], "The filter costs 500.")

        with patch.object(main.rag, "search", return_value=[]), \
                patch.object(
                    main,
                    "answer_erp_question",
                    return_value={
                        "reply": "A staff member will follow up.",
                        "needs_human": True,
                    },
                ):
            handoff = self.client.post(
                "/api/assistant/messages",
                json={"text": "Can it fit my custom machine?"},
            )
        self.assertEqual(handoff.status_code, 200)
        conversation_id = handoff.json()["conversation"]["id"]

        conversation = self.client.get("/api/assistant/conversation")
        self.assertEqual(conversation.status_code, 200)
        self.assertEqual(len(conversation.json()["messages"]), 4)

        self._login_admin()
        conversations = self.client.get("/api/admin/assistant/conversations")
        self.assertEqual(conversations.status_code, 200)
        self.assertEqual(conversations.json()[0]["status"], "needs_human")
        self.assertEqual(conversations.json()[0]["user"]["username"], "assistant-user")

        detail = self.client.get(f"/api/admin/assistant/conversations/{conversation_id}")
        self.assertEqual(detail.status_code, 200)
        self.assertEqual(len(detail.json()["messages"]), 4)

        reply = self.client.post(
            f"/api/admin/assistant/conversations/{conversation_id}/reply",
            json={"text": "Please share your machine model."},
        )
        self.assertEqual(reply.status_code, 200)
        self.assertEqual(reply.json()["role"], "agent")

        with self.session_factory() as db:
            saved = db.get(AssistantConversation, conversation_id)
            self.assertEqual(saved.status, "open")
            self.assertEqual(
                db.scalar(
                    select(AssistantMessage.id).where(
                        AssistantMessage.role == "agent"
                    )
                ),
                reply.json()["id"],
            )

    def test_assistant_requires_user_session_and_handoff_is_structured(self):
        unauthorized = self.client.post(
            "/api/assistant/messages",
            json={"text": "Hello"},
        )
        self.assertEqual(unauthorized.status_code, 401)

        raw = (
            '{"reply":"A staff member will verify this.",'
            '"needs_human":true}'
        )
        with patch.object(catalog.settings, "anthropic_api_key", "test-key"), \
                patch.object(catalog, "chat", return_value=raw):
            answer = catalog.answer_catalog_question(
                "Is it compatible?",
                "Filter: 500",
                "",
                "",
            )
        self.assertTrue(answer["needs_human"])
        self.assertEqual(answer["reply"], "A staff member will verify this.")

    def test_admin_assistant_query_is_authenticated_and_grounded(self):
        unauthorized = self.client.post(
            "/api/admin/assistant/query",
            json={"text": "Which stock is low?"},
        )
        self.assertEqual(unauthorized.status_code, 401)

        self._login_admin()
        answer_payload = {
            "reply": "Two SKUs are low.",
            "needs_human": False,
            "evidence": [{
                "tool": "list_low_stock",
                "result": {"total": 2, "returned": 2, "items": []},
            }],
        }
        with patch.object(
            main,
            "run_admin_agent",
            return_value=answer_payload,
        ) as answer:
            response = self.client.post(
                "/api/admin/assistant/query",
                json={"text": "Which stock is low?"},
            )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["reply"], "Two SKUs are low.")
        self.assertEqual(response.json()["evidence"], answer_payload["evidence"])
        self.assertEqual(answer.call_args.args[1], "Which stock is low?")
        with self.session_factory() as db:
            audit = db.scalar(
                select(AuditLog).where(AuditLog.action == "assistant_query")
            )
        self.assertEqual(audit.details["tools"], ["list_low_stock"])

    def test_admin_assistant_reports_missing_provider_configuration(self):
        self._login_admin()
        with patch.object(
            main,
            "run_admin_agent",
            side_effect=AIConfigurationError("AI is not configured. Set ANTHROPIC_API_KEY."),
        ):
            response = self.client.post(
                "/api/admin/assistant/query",
                json={"text": "What needs attention?"},
            )

        self.assertEqual(response.status_code, 503)
        self.assertIn("ANTHROPIC_API_KEY", response.json()["detail"])

    def test_erp_assistant_returns_structured_grounded_reply(self):
        raw = '{"reply":"2 pieces are available.","needs_human":false}'
        with patch.object(catalog.settings, "anthropic_api_key", "test-key"), \
                patch.object(catalog, "chat", return_value=raw):
            answer = catalog.answer_erp_question(
                "How many are available?",
                scope="customer user_id=1",
                stock_context="SKU-1 available: 2",
                order_context="none",
            )
        self.assertFalse(answer["needs_human"])
        self.assertEqual(answer["reply"], "2 pieces are available.")


if __name__ == "__main__":
    unittest.main()
