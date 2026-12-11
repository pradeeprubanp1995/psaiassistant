import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import catalog, main
from app.db import Base, get_db
from app.models import CatalogItem, CatalogSelection, Document


class CatalogTests(unittest.TestCase):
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

    def _login_user(self, username="catalog-user"):
        self.client.cookies.clear()
        registration = self.client.post(
            "/api/auth/register",
            json={"username": username, "password": "strong-password"},
        )
        self.assertEqual(registration.status_code, 201)
        login = self.client.post(
            "/api/auth/login",
            json={
                "username": username,
                "password": "strong-password",
                "role": "user",
            },
        )
        self.assertEqual(login.status_code, 200)

    def test_admin_catalog_crud_and_user_selection_are_visible_to_admin(self):
        self._login_admin()
        created = self.client.post(
            "/api/admin/catalog",
            json={
                "kind": "product",
                "name": "Filter",
                "description": "Replacement filter",
                "price": 500,
                "stock_quantity": 3,
                "stock_unit": "pieces",
                "active": True,
            },
        )
        self.assertEqual(created.status_code, 201)
        item_id = created.json()["id"]

        updated = self.client.patch(
            f"/api/admin/catalog/{item_id}",
            json={"stock_quantity": 2, "price": 475},
        )
        self.assertEqual(updated.status_code, 200)
        self.assertEqual(updated.json()["stock_quantity"], 2)

        self._login_user()
        catalog_items = self.client.get("/api/catalog")
        self.assertEqual(catalog_items.status_code, 200)
        self.assertEqual(catalog_items.json()[0]["name"], "Filter")

        selection = self.client.post(
            "/api/catalog/selections",
            json={"catalog_item_id": item_id, "note": "Need two pieces"},
        )
        self.assertEqual(selection.status_code, 201)
        self.assertEqual(selection.json()["item"]["name"], "Filter")
        self.assertEqual(
            self.client.post(
                "/api/catalog/selections",
                json={"catalog_item_id": item_id},
            ).status_code,
            409,
        )

        self._login_admin()
        selections = self.client.get("/api/admin/catalog/selections")
        self.assertEqual(selections.status_code, 200)
        self.assertEqual(selections.json()[0]["user"]["username"], "catalog-user")
        self.assertEqual(selections.json()[0]["note"], "Need two pieces")

        status = self.client.patch(
            f"/api/admin/catalog/selections/{selection.json()['id']}",
            json={"status": "contacted"},
        )
        self.assertEqual(status.status_code, 200)
        self.assertEqual(status.json()["status"], "contacted")

    def test_pdf_upload_indexes_document_and_imports_catalog_items(self):
        self._login_admin()
        extracted = [{
            "kind": "product",
            "name": "Pump",
            "description": "Water pump",
            "price": 1200,
            "stock_quantity": 6,
            "stock_unit": "units",
        }]
        with patch.object(main.rag, "extract_pdf_text", return_value="Pump details"), \
                patch.object(main.rag, "embed", return_value=[[1.0, 0.0]]), \
                patch.object(main, "extract_catalog_items", return_value=extracted):
            response = self.client.post(
                "/api/documents",
                files={"file": ("catalog.pdf", b"pdf-data", "application/pdf")},
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["catalog_items"], 1)
        with self.session_factory() as db:
            document = db.scalar(select(Document))
            item = db.scalar(select(CatalogItem))
            self.assertEqual(item.name, "Pump")
            self.assertEqual(item.source_document_id, document.id)
            self.assertEqual(db.scalar(select(CatalogSelection.id)), None)

    def test_catalog_extraction_uses_only_structured_ai_output(self):
        raw = (
            '{"items":[{"kind":"service","name":"Installation",'
            '"description":"On-site installation","price":2500,'
            '"stock_quantity":99,"stock_unit":"units"}]}'
        )
        with patch.object(catalog.settings, "anthropic_api_key", "test-key"), \
                patch.object(catalog, "chat", return_value=raw):
            items = catalog.extract_catalog_items("Installation service details")

        self.assertEqual(items[0]["kind"], "service")
        self.assertIsNone(items[0]["stock_quantity"])
        self.assertEqual(items[0]["price"], 2500)


if __name__ == "__main__":
    unittest.main()
