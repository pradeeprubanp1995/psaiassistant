import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import main, tasks
from app.db import Base, get_db
from app.models import NotificationDelivery, StockBrand, StockCategory


class NotificationTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        Base.metadata.create_all(self.engine)
        self.session_factory = sessionmaker(self.engine, expire_on_commit=False)
        with self.session_factory() as db:
            db.add_all([
                StockBrand(name="Jaquar"),
                StockCategory(name="Fans"),
            ])
            db.commit()

        def override_get_db():
            with self.session_factory() as db:
                yield db

        self.previous_override = main.app.dependency_overrides.get(get_db)
        main.app.dependency_overrides[get_db] = override_get_db
        self.patches = [
            patch.object(main.s, "admin_username", "admin"),
            patch.object(main.s, "admin_password", "admin-password"),
            patch.object(main.s, "app_env", "development"),
            patch.object(main.s, "admin_phone", "+919000000000"),
            patch.object(main.s, "admin_email", "admin@example.com"),
        ]
        for setting_patch in self.patches:
            setting_patch.start()
        self.client = TestClient(main.app)

    def tearDown(self):
        if self.previous_override is None:
            main.app.dependency_overrides.pop(get_db, None)
        else:
            main.app.dependency_overrides[get_db] = self.previous_override
        for setting_patch in reversed(self.patches):
            setting_patch.stop()
        Base.metadata.drop_all(self.engine)
        self.engine.dispose()

    def _login_admin(self):
        self.client.cookies.clear()
        response = self.client.post(
            "/api/auth/login",
            json={
                "username": "admin",
                "password": "admin-password",
                "role": "admin",
            },
        )
        self.assertEqual(response.status_code, 200)

    def _create_stock(self):
        self._login_admin()
        response = self.client.post(
            "/api/admin/stock",
            json={
                "sku": "JQ-FAN-001",
                "brand": "Jaquar",
                "category": "Fans",
                "name": "Ceiling Fan",
                "unit": "pieces",
                "cost_price": 2000,
                "selling_price": 2500,
                "in_hand": 10,
                "reserved": 0,
                "sold": 0,
                "reorder_level": 2,
                "active": True,
            },
        )
        self.assertEqual(response.status_code, 201)
        return response.json()["id"]

    def test_order_queues_whatsapp_and_email_notifications(self):
        stock_id = self._create_stock()
        self.client.cookies.clear()
        registration = self.client.post(
            "/api/auth/register",
            json={
                "username": "notify-user",
                "password": "strong-password",
                "email": "buyer@example.com",
                "phone": "+919876543210",
            },
        )
        self.assertEqual(registration.status_code, 201)
        login = self.client.post(
            "/api/auth/login",
            json={
                "username": "notify-user",
                "password": "strong-password",
                "role": "user",
            },
        )
        self.assertEqual(login.status_code, 200)
        order = self.client.post(
            "/api/orders",
            json={
                "items": [{"stock_item_id": stock_id, "quantity": 2}],
            },
        )
        self.assertEqual(order.status_code, 201)

        with self.session_factory() as db:
            deliveries = db.scalars(
                select(NotificationDelivery).where(
                    NotificationDelivery.event == "order_placed"
                )
            ).all()
            self.assertEqual({item.channel for item in deliveries}, {"whatsapp", "email"})
            self.assertEqual({item.recipient for item in deliveries}, {
                "+919876543210",
                "buyer@example.com",
            })

        self._login_admin()
        confirmed = self.client.patch(
            f"/api/admin/orders/{order.json()['id']}",
            json={"status": "confirmed"},
        )
        self.assertEqual(confirmed.status_code, 200)
        with self.session_factory() as db:
            self.assertEqual(
                db.scalar(
                    select(NotificationDelivery.id).where(
                        NotificationDelivery.event == "order_confirmed"
                    )
                )
                is not None,
                True,
            )

    def test_pending_notifications_are_sent_by_worker(self):
        stock_id = self._create_stock()
        self.client.cookies.clear()
        self.client.post(
            "/api/auth/register",
            json={
                "username": "worker-user",
                "password": "strong-password",
                "email": "worker@example.com",
                "phone": "+919876543211",
            },
        )
        self.client.post(
            "/api/auth/login",
            json={
                "username": "worker-user",
                "password": "strong-password",
                "role": "user",
            },
        )
        self.client.post(
            "/api/orders",
            json={"items": [{"stock_item_id": stock_id, "quantity": 1}]},
        )

        with patch.object(tasks, "SessionLocal", self.session_factory), \
                patch.object(tasks, "send_notification", return_value=True):
            tasks.send_pending_notifications.run()

        with self.session_factory() as db:
            deliveries = db.scalars(select(NotificationDelivery)).all()
            self.assertTrue(deliveries)
            self.assertTrue(all(item.status == "sent" for item in deliveries))
            self.assertTrue(all(item.attempts == 1 for item in deliveries))


if __name__ == "__main__":
    unittest.main()
