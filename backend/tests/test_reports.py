import io
import unittest
from datetime import date, timedelta
from unittest.mock import patch

from fastapi.testclient import TestClient
from openpyxl import load_workbook
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import main
from app.db import Base, get_db
from app.models import StockBrand, StockCategory


class ReportTests(unittest.TestCase):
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

    def _create_sale(self):
        self._login_admin()
        stock = self.client.post(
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
        self.assertEqual(stock.status_code, 201)

        self.client.cookies.clear()
        self.client.post(
            "/api/auth/register",
            json={
                "username": "report-user",
                "password": "strong-password",
                "display_name": "Report User",
            },
        )
        self.client.post(
            "/api/auth/login",
            json={
                "username": "report-user",
                "password": "strong-password",
                "role": "user",
            },
        )
        order = self.client.post(
            "/api/orders",
            json={
                "items": [
                    {"stock_item_id": stock.json()["id"], "quantity": 2},
                ]
            },
        )
        self.assertEqual(order.status_code, 201)

        self._login_admin()
        confirmed = self.client.patch(
            f"/api/admin/orders/{order.json()['id']}",
            json={"status": "confirmed"},
        )
        self.assertEqual(confirmed.status_code, 200)

    def test_report_aggregates_sales_stock_and_customer_activity(self):
        self._create_sale()
        today = date.today()
        report = self.client.get(
            "/api/admin/reports",
            params={
                "date_from": today.isoformat(),
                "date_to": today.isoformat(),
            },
        )
        self.assertEqual(report.status_code, 200)
        payload = report.json()
        self.assertEqual(payload["summary"]["revenue"], 5000)
        self.assertEqual(payload["summary"]["sold_units"], 2)
        self.assertEqual(payload["summary"]["sales_orders"], 1)
        self.assertEqual(payload["brand_sales"][0]["brand"], "Jaquar")
        self.assertEqual(payload["customer_activity"][0]["customer"], "Report User")
        self.assertEqual(payload["top_users"][0]["customer"], "Report User")
        self.assertEqual(payload["stock_status"][0]["count"], 1)

        dashboard = self.client.get("/api/admin/dashboard")
        self.assertEqual(dashboard.status_code, 200)
        self.assertEqual(dashboard.json()["summary"]["sold_value"], 5000)
        self.assertEqual(dashboard.json()["summary"]["average_selling_price"], 2500)
        self.assertEqual(dashboard.json()["top_users"][0]["user_id"], 1)

    def test_report_exports_are_downloadable(self):
        self._create_sale()
        today = date.today().isoformat()
        params = {"date_from": today, "date_to": today}

        excel = self.client.get("/api/admin/reports/export.xlsx", params=params)
        self.assertEqual(excel.status_code, 200)
        workbook = load_workbook(io.BytesIO(excel.content))
        self.assertIn("Brand Sales", workbook.sheetnames)

        csv_response = self.client.get("/api/admin/reports/export.csv", params=params)
        self.assertEqual(csv_response.status_code, 200)
        self.assertIn("Brand Sales", csv_response.text)

        pdf = self.client.get("/api/admin/reports/export.pdf", params=params)
        self.assertEqual(pdf.status_code, 200)
        self.assertTrue(pdf.content.startswith(b"%PDF"))

    def test_report_rejects_invalid_or_oversized_range(self):
        self._login_admin()
        today = date.today()
        invalid = self.client.get(
            "/api/admin/reports",
            params={
                "date_from": today.isoformat(),
                "date_to": (today - timedelta(days=1)).isoformat(),
            },
        )
        self.assertEqual(invalid.status_code, 422)

        oversized = self.client.get(
            "/api/admin/reports",
            params={
                "date_from": (today - timedelta(days=367)).isoformat(),
                "date_to": today.isoformat(),
            },
        )
        self.assertEqual(oversized.status_code, 422)

    def test_report_order_rows_support_customer_brand_category_and_quantity_filters(self):
        self._create_sale()
        today = date.today().isoformat()
        rows = self.client.get(
            "/api/admin/reports/orders",
            params={
                "date_from": today,
                "date_to": today,
                "customer": "Report",
                "brand": "Jaquar",
                "category": "Fans",
                "status": "confirmed",
                "min_quantity": 2,
            },
        )
        self.assertEqual(rows.status_code, 200)
        self.assertEqual(len(rows.json()), 1)
        self.assertEqual(rows.json()[0]["customer"], "Report User")
        self.assertEqual(rows.json()[0]["items"][0]["quantity"], 2)

        no_match = self.client.get(
            "/api/admin/reports/orders",
            params={
                "date_from": today,
                "date_to": today,
                "brand": "Jaquar",
                "category": "Fans",
                "min_quantity": 3,
            },
        )
        self.assertEqual(no_match.status_code, 200)
        self.assertEqual(no_match.json(), [])


if __name__ == "__main__":
    unittest.main()
