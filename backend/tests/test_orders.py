import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import main
from app.db import Base, get_db
from app.models import StockBrand, StockCategory, StockItem


class OrderTests(unittest.TestCase):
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

    def _login_user(self):
        self.client.cookies.clear()
        registration = self.client.post(
            "/api/auth/register",
            json={
                "username": "wholesale-user",
                "password": "strong-password",
                "display_name": "Wholesale User",
            },
        )
        self.assertIn(registration.status_code, {201, 409})
        response = self.client.post(
            "/api/auth/login",
            json={
                "username": "wholesale-user",
                "password": "strong-password",
                "role": "user",
            },
        )
        self.assertEqual(response.status_code, 200)

    def _create_stock(self, quantity=10):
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
                "selling_price": 2400,
                "in_hand": quantity,
                "reserved": 0,
                "sold": 0,
                "reorder_level": 2,
                "active": True,
            },
        )
        self.assertEqual(response.status_code, 201)
        return response.json()["id"]

    def test_order_reserves_confirms_and_delivers_stock(self):
        stock_id = self._create_stock()
        self._login_user()
        order = self.client.post(
            "/api/orders",
            json={
                "items": [{"stock_item_id": stock_id, "quantity": 3}],
                "note": "Deliver on Friday",
            },
        )
        self.assertEqual(order.status_code, 201)
        order_id = order.json()["id"]
        self.assertEqual(order.json()["status"], "pending")
        self.assertEqual(order.json()["total"], 7200)

        with self.session_factory() as db:
            item = db.get(StockItem, stock_id)
            self.assertEqual(item.reserved_quantity, 3)
            self.assertEqual(item.in_hand_quantity, 10)

        self._login_admin()
        confirmed = self.client.patch(
            f"/api/admin/orders/{order_id}",
            json={"status": "confirmed"},
        )
        self.assertEqual(confirmed.status_code, 200)
        with self.session_factory() as db:
            item = db.get(StockItem, stock_id)
            self.assertEqual(item.reserved_quantity, 0)
            self.assertEqual(item.in_hand_quantity, 7)
            self.assertEqual(item.sold_quantity, 3)

        packed = self.client.patch(
            f"/api/admin/orders/{order_id}",
            json={"status": "packed"},
        )
        self.assertEqual(packed.status_code, 200)
        delivered = self.client.patch(
            f"/api/admin/orders/{order_id}",
            json={"status": "delivered"},
        )
        self.assertEqual(delivered.status_code, 200)
        self.assertEqual(delivered.json()["status"], "delivered")

    def test_reject_releases_reservation_and_cancel_restores_confirmed_stock(self):
        stock_id = self._create_stock()
        self._login_user()
        rejected = self.client.post(
            "/api/orders",
            json={"items": [{"stock_item_id": stock_id, "quantity": 4}]},
        )
        rejected_id = rejected.json()["id"]
        self._login_admin()
        self.assertEqual(
            self.client.patch(
                f"/api/admin/orders/{rejected_id}",
                json={"status": "rejected"},
            ).status_code,
            200,
        )
        with self.session_factory() as db:
            item = db.get(StockItem, stock_id)
            self.assertEqual(item.reserved_quantity, 0)

        self._login_user()
        confirmed = self.client.post(
            "/api/orders",
            json={"items": [{"stock_item_id": stock_id, "quantity": 2}]},
        )
        confirmed_id = confirmed.json()["id"]
        self._login_admin()
        self.client.patch(
            f"/api/admin/orders/{confirmed_id}",
            json={"status": "confirmed"},
        )
        cancelled = self.client.patch(
            f"/api/admin/orders/{confirmed_id}",
            json={"status": "cancelled"},
        )
        self.assertEqual(cancelled.status_code, 200)
        with self.session_factory() as db:
            item = db.get(StockItem, stock_id)
            self.assertEqual(item.in_hand_quantity, 10)
            self.assertEqual(item.sold_quantity, 0)

        self._login_user()
        packed = self.client.post(
            "/api/orders",
            json={"items": [{"stock_item_id": stock_id, "quantity": 1}]},
        )
        packed_id = packed.json()["id"]
        self._login_admin()
        self.client.patch(
            f"/api/admin/orders/{packed_id}",
            json={"status": "confirmed"},
        )
        self.client.patch(
            f"/api/admin/orders/{packed_id}",
            json={"status": "packed"},
        )
        cancelled_packed = self.client.patch(
            f"/api/admin/orders/{packed_id}",
            json={"status": "cancelled"},
        )
        self.assertEqual(cancelled_packed.status_code, 200)
        with self.session_factory() as db:
            item = db.get(StockItem, stock_id)
            self.assertEqual(item.in_hand_quantity, 10)
            self.assertEqual(item.sold_quantity, 0)

    def test_order_enforces_available_quantity_and_status_rules(self):
        stock_id = self._create_stock(quantity=2)
        self._login_user()
        too_many = self.client.post(
            "/api/orders",
            json={"items": [{"stock_item_id": stock_id, "quantity": 3}]},
        )
        self.assertEqual(too_many.status_code, 409)

        order = self.client.post(
            "/api/orders",
            json={"items": [{"stock_item_id": stock_id, "quantity": 2}]},
        )
        order_id = order.json()["id"]
        self._login_admin()
        invalid = self.client.patch(
            f"/api/admin/orders/{order_id}",
            json={"status": "delivered"},
        )
        self.assertEqual(invalid.status_code, 409)

        self.client.patch(
            f"/api/admin/orders/{order_id}",
            json={"status": "confirmed"},
        )
        self._login_user()
        self.assertEqual(self.client.get("/api/admin/orders").status_code, 403)

    def test_user_analytics_contains_only_the_users_completed_orders(self):
        stock_id = self._create_stock()
        self._login_user()
        order = self.client.post(
            "/api/orders",
            json={"items": [{"stock_item_id": stock_id, "quantity": 2}]},
        )
        self.assertEqual(order.status_code, 201)
        self._login_admin()
        self.client.patch(
            f"/api/admin/orders/{order.json()['id']}",
            json={"status": "confirmed"},
        )

        self._login_user()
        analytics = self.client.get("/api/orders/analytics")
        self.assertEqual(analytics.status_code, 200)
        self.assertEqual(analytics.json()["summary"]["revenue"], 4800)
        self.assertEqual(analytics.json()["summary"]["units"], 2)
        self.assertEqual(analytics.json()["brand_sales"][0]["brand"], "Jaquar")

    def test_confirmation_applies_profit_and_free_items_to_stock(self):
        stock_id = self._create_stock(quantity=12)
        self._login_user()
        order = self.client.post(
            "/api/orders",
            json={"items": [{"stock_item_id": stock_id, "quantity": 10}]},
        )
        self.assertEqual(order.status_code, 201)
        order_id = order.json()["id"]

        self._login_admin()
        confirmed = self.client.patch(
            f"/api/admin/orders/{order_id}",
            json={
                "status": "confirmed",
                "profit_mode": "percent",
                "profit_value": 20,
                "free_items": [
                    {"stock_item_id": stock_id, "quantity": 1},
                ],
            },
        )
        self.assertEqual(confirmed.status_code, 200)
        self.assertEqual(confirmed.json()["profit_amount"], 4000)
        self.assertEqual(confirmed.json()["total"], 24000)
        self.assertEqual(confirmed.json()["free_items"][0]["quantity"], 1)

        with self.session_factory() as db:
            item = db.get(StockItem, stock_id)
            self.assertEqual(item.in_hand_quantity, 1)
            self.assertEqual(item.reserved_quantity, 0)
            self.assertEqual(item.sold_quantity, 10)

    def test_confirmation_rejects_profit_below_cost(self):
        stock_id = self._create_stock()
        self._login_user()
        order = self.client.post(
            "/api/orders",
            json={"items": [{"stock_item_id": stock_id, "quantity": 2}]},
        )
        self._login_admin()
        response = self.client.patch(
            f"/api/admin/orders/{order.json()['id']}",
            json={
                "status": "confirmed",
                "profit_mode": "amount",
                "profit_value": -1,
            },
        )
        self.assertEqual(response.status_code, 422)


if __name__ == "__main__":
    unittest.main()
