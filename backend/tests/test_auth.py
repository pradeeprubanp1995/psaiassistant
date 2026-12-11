import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import main
from app.db import Base, get_db
from app.models import AuthSession, User


class AuthenticationTests(unittest.TestCase):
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
        self.admin_username = patch.object(main.s, "admin_username", "admin")
        self.admin_password = patch.object(main.s, "admin_password", "admin-password")
        self.admin_key = patch.object(main.s, "admin_api_key", "test-admin-key")
        self.app_env = patch.object(main.s, "app_env", "development")
        self.admin_username.start()
        self.admin_password.start()
        self.admin_key.start()
        self.app_env.start()
        self.client = TestClient(main.app)

    def tearDown(self):
        if self.previous_override is None:
            main.app.dependency_overrides.pop(get_db, None)
        else:
            main.app.dependency_overrides[get_db] = self.previous_override
        self.app_env.stop()
        self.admin_key.stop()
        self.admin_password.stop()
        self.admin_username.stop()
        Base.metadata.drop_all(self.engine)
        self.engine.dispose()

    def test_user_can_register_login_and_access_only_user_identity(self):
        registration = self.client.post(
            "/api/auth/register",
            json={
                "username": "customer1",
                "password": "strong-password",
                "display_name": "Customer One",
            },
        )
        self.assertEqual(registration.status_code, 201)
        with self.session_factory() as db:
            user = db.scalar(select(User).where(User.username == "customer1"))
            self.assertNotEqual(user.password_hash, "strong-password")

        login = self.client.post(
            "/api/auth/login",
            json={
                "username": "customer1",
                "password": "strong-password",
                "role": "user",
            },
        )
        self.assertEqual(login.status_code, 200)
        self.assertEqual(login.json()["role"], "user")
        self.assertEqual(self.client.get("/api/auth/me").json()["username"], "customer1")
        self.assertEqual(self.client.get("/api/admin/users").status_code, 403)

    def test_admin_can_login_manage_users_and_user_session_is_revoked_when_disabled(self):
        self.client.post(
            "/api/auth/register",
            json={"username": "customer2", "password": "strong-password"},
        )
        user_login = self.client.post(
            "/api/auth/login",
            json={
                "username": "customer2",
                "password": "strong-password",
                "role": "user",
            },
        )
        self.assertEqual(user_login.status_code, 200)
        self.client.cookies.clear()

        admin_login = self.client.post(
            "/api/auth/login",
            json={
                "username": "admin",
                "password": "admin-password",
                "role": "admin",
            },
        )
        self.assertEqual(admin_login.status_code, 200)
        users = self.client.get("/api/admin/users")
        self.assertEqual(users.status_code, 200)
        user_id = users.json()[0]["id"]

        disabled = self.client.patch(
            f"/api/admin/users/{user_id}",
            json={"active": False},
        )
        self.assertEqual(disabled.status_code, 200)
        self.assertFalse(disabled.json()["active"])

        self.client.cookies.clear()
        re_login = self.client.post(
            "/api/auth/login",
            json={
                "username": "customer2",
                "password": "strong-password",
                "role": "user",
            },
        )
        self.assertEqual(re_login.status_code, 403)

    def test_logout_revokes_session_and_api_key_compatibility_remains(self):
        login = self.client.post(
            "/api/auth/login",
            json={
                "username": "admin",
                "password": "admin-password",
                "role": "admin",
            },
        )
        self.assertEqual(login.status_code, 200)
        self.assertEqual(self.client.get("/api/auth/me").status_code, 200)
        self.assertEqual(self.client.post("/api/auth/logout").status_code, 200)
        self.assertEqual(self.client.get("/api/auth/me").status_code, 401)
        self.assertEqual(
            self.client.get("/api/stats", headers={"X-API-Key": "test-admin-key"}).status_code,
            200,
        )

    def test_admin_audit_trail_records_login_and_is_readable(self):
        login = self.client.post(
            "/api/auth/login",
            json={
                "username": "admin",
                "password": "admin-password",
                "role": "admin",
            },
        )
        self.assertEqual(login.status_code, 200)
        audit = self.client.get("/api/admin/audit")
        self.assertEqual(audit.status_code, 200)
        self.assertEqual(audit.json()[0]["action"], "login")
        self.assertEqual(audit.json()[0]["actor_role"], "admin")

    def test_duplicate_and_reserved_usernames_are_rejected(self):
        reserved = self.client.post(
            "/api/auth/register",
            json={"username": "admin", "password": "strong-password"},
        )
        duplicate = self.client.post(
            "/api/auth/register",
            json={"username": "customer3", "password": "strong-password"},
        )
        duplicate_again = self.client.post(
            "/api/auth/register",
            json={"username": "customer3", "password": "another-password"},
        )
        self.assertEqual(reserved.status_code, 409)
        self.assertEqual(duplicate.status_code, 201)
        self.assertEqual(duplicate_again.status_code, 409)

        with self.session_factory() as db:
            self.assertEqual(db.scalar(select(AuthSession.id)), None)


if __name__ == "__main__":
    unittest.main()
