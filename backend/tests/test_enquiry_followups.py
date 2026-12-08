import unittest
from datetime import datetime, timedelta
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import main
from app.db import Base, get_db
from app.models import Customer, Enquiry, Followup


class EnquiryFollowupTests(unittest.TestCase):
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
        self.api_key = patch.object(main.s, "admin_api_key", "test-admin-key")
        self.api_key.start()
        self.client = TestClient(main.app)
        with self.session_factory() as db:
            customer = Customer(phone="123", name="Test customer")
            db.add(customer)
            db.flush()
            enquiry = Enquiry(customer_id=customer.id, status="new")
            db.add(enquiry)
            db.commit()
            self.enquiry_id = enquiry.id
            self.customer_id = customer.id

    def tearDown(self):
        if self.previous_override is None:
            main.app.dependency_overrides.pop(get_db, None)
        else:
            main.app.dependency_overrides[get_db] = self.previous_override
        self.api_key.stop()
        Base.metadata.drop_all(self.engine)
        self.engine.dispose()

    def test_followup_is_associated_and_returned_in_enquiry_detail(self):
        due_at = (datetime.now().astimezone() + timedelta(hours=2)).isoformat()
        response = self.client.post(
            f"/api/enquiries/{self.enquiry_id}/followups",
            headers={"X-API-Key": "test-admin-key"},
            json={
                "kind": "service",
                "message": "Please contact us about your service request.",
                "due_at": due_at,
            },
        )

        self.assertEqual(response.status_code, 200)
        followup_id = response.json()["id"]
        with self.session_factory() as db:
            saved = db.get(Followup, followup_id)
            self.assertEqual(saved.enquiry_id, self.enquiry_id)
            self.assertEqual(saved.customer_id, self.customer_id)

        detail = self.client.get(
            f"/api/enquiries/{self.enquiry_id}",
            headers={"X-API-Key": "test-admin-key"},
        )
        self.assertEqual(detail.status_code, 200)
        self.assertEqual([item["id"] for item in detail.json()["followups"]], [followup_id])

    def test_past_and_blank_followups_are_rejected(self):
        headers = {"X-API-Key": "test-admin-key"}
        past = self.client.post(
            f"/api/enquiries/{self.enquiry_id}/followups",
            headers=headers,
            json={
                "kind": "service",
                "message": "Follow up",
                "due_at": (datetime.now() - timedelta(minutes=1)).isoformat(),
            },
        )
        blank = self.client.post(
            f"/api/enquiries/{self.enquiry_id}/followups",
            headers=headers,
            json={
                "kind": "service",
                "message": "   ",
                "due_at": (datetime.now() + timedelta(hours=1)).isoformat(),
            },
        )
        self.assertEqual(past.status_code, 422)
        self.assertEqual(blank.status_code, 422)

    def test_stats_include_lead_counts_conversion_and_overdue_followups(self):
        with self.session_factory() as db:
            db.add_all([
                Enquiry(customer_id=self.customer_id, status="needs_human"),
                Enquiry(customer_id=self.customer_id, status="converted"),
            ])
            db.add(Followup(
                customer_id=self.customer_id,
                enquiry_id=self.enquiry_id,
                kind="service",
                message="Overdue",
                due_at=datetime.now() - timedelta(minutes=1),
            ))
            db.commit()

        response = self.client.get("/api/stats", headers={"X-API-Key": "test-admin-key"})

        self.assertEqual(response.status_code, 200)
        stats = response.json()
        self.assertEqual(stats["new_enquiries"], 1)
        self.assertEqual(stats["human_pending"], 1)
        self.assertEqual(stats["converted_enquiries"], 1)
        self.assertEqual(stats["conversion_rate_percent"], 33.3)
        self.assertEqual(stats["overdue_followups"], 1)

    def test_followup_endpoint_requires_admin_key(self):
        response = self.client.post(
            f"/api/enquiries/{self.enquiry_id}/followups",
            json={
                "kind": "service",
                "message": "Follow up",
                "due_at": (datetime.now() + timedelta(hours=1)).isoformat(),
            },
        )
        self.assertEqual(response.status_code, 401)


if __name__ == "__main__":
    unittest.main()
