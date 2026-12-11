import io
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from openpyxl import Workbook
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import main, stock
from app.db import Base, get_db
from app.models import StockBrand, StockCategory, StockItem


class StockTests(unittest.TestCase):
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
                StockBrand(name="KEI"),
                StockBrand(name="Hi-Fi"),
                StockBrand(name="Test Brand"),
                StockCategory(name="Fans"),
                StockCategory(name="LED Lights"),
                StockCategory(name="Switches"),
                StockCategory(name="Wires"),
                StockCategory(name="Accessories"),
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
        self.client.post(
            "/api/auth/login",
            json={
                "username": "admin",
                "password": "admin-password",
                "role": "admin",
            },
        )

    def tearDown(self):
        if self.previous_override is None:
            main.app.dependency_overrides.pop(get_db, None)
        else:
            main.app.dependency_overrides[get_db] = self.previous_override
        for setting_patch in reversed(self.patches):
            setting_patch.stop()
        Base.metadata.drop_all(self.engine)
        self.engine.dispose()

    def _stock_payload(self, **changes):
        payload = {
            "sku": "JQ-FAN-001",
            "brand": "Jaquar",
            "category": "Fans",
            "name": "Ceiling Fan",
            "description": "1200 mm ceiling fan",
            "unit": "pieces",
            "cost_price": 2200,
            "selling_price": 2500,
            "in_hand": 20,
            "reserved": 2,
            "sold": 5,
            "reorder_level": 5,
            "active": True,
        }
        payload.update(changes)
        return payload

    def test_admin_stock_crud_filters_and_summary(self):
        created = self.client.post("/api/admin/stock", json=self._stock_payload())
        self.assertEqual(created.status_code, 201)
        item_id = created.json()["id"]
        self.assertEqual(created.json()["available"], 18)
        self.assertEqual(created.json()["status"], "in_stock")

        updated = self.client.patch(
            f"/api/admin/stock/{item_id}",
            json={"in_hand": 7, "reserved": 3},
        )
        self.assertEqual(updated.status_code, 200)
        self.assertEqual(updated.json()["status"], "low_stock")

        filtered = self.client.get(
            "/api/admin/stock",
            params={"brand": "Jaquar", "status": "low_stock", "search": "ceiling"},
        )
        self.assertEqual(filtered.status_code, 200)
        self.assertEqual(len(filtered.json()), 1)

        summary = self.client.get("/api/admin/stock/summary")
        self.assertEqual(summary.status_code, 200)
        self.assertEqual(summary.json()["low_stock"], 1)
        self.assertEqual(summary.json()["available"], 4)

    def test_stock_rejects_invalid_brand_and_reserved_quantity(self):
        invalid_brand = self.client.post(
            "/api/admin/stock",
            json=self._stock_payload(brand="Unknown"),
        )
        self.assertEqual(invalid_brand.status_code, 422)

        invalid_reserved = self.client.post(
            "/api/admin/stock",
            json=self._stock_payload(in_hand=2, reserved=3),
        )
        self.assertEqual(invalid_reserved.status_code, 422)

        created = self.client.post("/api/admin/stock", json=self._stock_payload())
        self.assertEqual(created.status_code, 201)
        null_update = self.client.patch(
            f"/api/admin/stock/{created.json()['id']}",
            json={"brand": None},
        )
        self.assertEqual(null_update.status_code, 422)

    def test_admin_can_manage_brands_and_categories(self):
        brand = self.client.post(
            "/api/admin/stock/brands",
            json={"name": "Havells"},
        )
        self.assertEqual(brand.status_code, 201)
        category = self.client.post(
            "/api/admin/stock/categories",
            json={"name": "MCBs"},
        )
        self.assertEqual(category.status_code, 201)

        created = self.client.post(
            "/api/admin/stock",
            json=self._stock_payload(
                sku="HAV-MCB-001",
                brand="Havells",
                category="MCBs",
            ),
        )
        self.assertEqual(created.status_code, 201)

        renamed = self.client.patch(
            f"/api/admin/stock/brands/{brand.json()['id']}",
            json={"name": "Havells Electrical"},
        )
        self.assertEqual(renamed.status_code, 200)
        with self.session_factory() as db:
            item = db.get(StockItem, created.json()["id"])
            self.assertEqual(item.brand, "Havells Electrical")

    def test_excel_import_upserts_and_export_returns_workbook(self):
        workbook = Workbook()
        sheet = workbook.active
        sheet.append(stock.HEADERS)
        sheet.append([
            "KEI-WIRE-001",
            "KEI",
            "Wires",
            "Copper Wire",
            "1 sq mm",
            "roll",
            900,
            1100,
            50,
            5,
            10,
            10,
        ])
        output = io.BytesIO()
        workbook.save(output)

        imported = self.client.post(
            "/api/admin/stock/import",
            files={"file": ("stock.xlsx", output.getvalue(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
        )
        self.assertEqual(imported.status_code, 200)
        self.assertEqual(imported.json(), {"created": 1, "updated": 0, "total": 1})

        imported_again = self.client.post(
            "/api/admin/stock/import",
            files={"file": ("stock.xlsx", output.getvalue(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
        )
        self.assertEqual(imported_again.json()["updated"], 1)

        exported = self.client.get("/api/admin/stock/export.xlsx")
        self.assertEqual(exported.status_code, 200)
        self.assertEqual(
            exported.headers["content-type"],
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )

    def test_excel_import_returns_detailed_validation_error(self):
        workbook = Workbook()
        sheet = workbook.active
        sheet.append(stock.HEADERS)
        sheet.append([
            "BAD-ROW",
            "Unknown",
            "Fans",
            "Invalid Brand",
            "",
            "pieces",
            100,
            120,
            5,
            0,
            0,
            1,
        ])
        output = io.BytesIO()
        workbook.save(output)

        response = self.client.post(
            "/api/admin/stock/import",
            files={
                "file": (
                    "bad-stock.xlsx",
                    output.getvalue(),
                    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                )
            },
        )
        self.assertEqual(response.status_code, 422)
        self.assertIn("bad-stock.xlsx", response.json()["detail"])
        self.assertIn("active configured brand", response.json()["detail"])

    def test_pdf_parser_accepts_delimited_stock_table(self):
        page = unittest.mock.Mock()
        page.extract_text.return_value = (
            "sku|brand|category|name|description|unit|cost_price|selling_price|"
            "in_hand|reserved|sold|reorder_level\n"
            "HF-LED-01|Hi-Fi|LED Lights|LED Panel|12W panel|pieces|450|550|30|0|8|5"
        )
        with patch.object(stock, "PdfReader", return_value=unittest.mock.Mock(pages=[page])):
            rows = stock.parse_pdf(b"pdf")

        self.assertEqual(rows[0]["sku"], "HF-LED-01")
        self.assertEqual(rows[0]["in_hand"], 30)


if __name__ == "__main__":
    unittest.main()
