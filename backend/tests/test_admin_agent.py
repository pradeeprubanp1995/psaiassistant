import unittest
from datetime import datetime, timedelta
from unittest.mock import patch

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.admin_agent import AgentToolError, execute_admin_tool, run_admin_agent
from app.db import Base
from app.models import (
    Customer,
    Enquiry,
    Message,
    Order,
    OrderItem,
    StockItem,
    User,
)


class AdminAgentTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        Base.metadata.create_all(self.engine)
        self.session_factory = sessionmaker(self.engine, expire_on_commit=False)
        self.db = self.session_factory()
        self.user = User(
            username="agent-customer",
            password_hash="test-hash",
            display_name="Sample Buyer",
        )
        self.db.add(self.user)
        self.db.flush()

        self.low_stock = StockItem(
            sku="SKU-LOW",
            brand="Sample Brand",
            category="Filters",
            name="Low item",
            in_hand_quantity=4,
            reserved_quantity=1,
            reorder_level=3,
            cost_price=5,
            selling_price=12,
            active=True,
        )
        self.out_of_stock = StockItem(
            sku="SKU-OUT",
            brand="Sample Brand",
            category="Filters",
            name="Out item",
            in_hand_quantity=2,
            reserved_quantity=2,
            reorder_level=1,
            selling_price=10,
            active=True,
        )
        self.normal_stock = StockItem(
            sku="SKU-OK",
            brand="Sample Brand",
            category="Filters",
            name="Available item",
            in_hand_quantity=10,
            reorder_level=2,
            selling_price=20,
            active=True,
        )
        self.db.add_all([self.low_stock, self.out_of_stock, self.normal_stock])
        self.db.flush()

        pending_order = Order(user_id=self.user.id, status="pending")
        delivered_order = Order(user_id=self.user.id, status="delivered")
        self.db.add_all([pending_order, delivered_order])
        self.db.flush()
        self.db.add_all([
            OrderItem(
                order_id=pending_order.id,
                stock_item_id=self.low_stock.id,
                sku=self.low_stock.sku,
                brand=self.low_stock.brand,
                category=self.low_stock.category,
                name=self.low_stock.name,
                unit="pieces",
                quantity=2,
                unit_price=50,
                line_total=100,
            ),
            OrderItem(
                order_id=delivered_order.id,
                stock_item_id=self.normal_stock.id,
                sku=self.normal_stock.sku,
                brand=self.normal_stock.brand,
                category=self.normal_stock.category,
                name=self.normal_stock.name,
                unit="pieces",
                quantity=3,
                unit_price=50,
                line_total=150,
            ),
        ])

        customer = Customer(phone="+10000000000", name="Sample Lead")
        self.db.add(customer)
        self.db.flush()
        enquiry = Enquiry(
            customer_id=customer.id,
            status="needs_human",
            created_at=datetime.now() - timedelta(hours=1),
        )
        closed_enquiry = Enquiry(customer_id=customer.id, status="converted")
        self.db.add_all([enquiry, closed_enquiry])
        self.db.flush()
        self.db.add_all([
            Message(
                customer_id=customer.id,
                enquiry_id=enquiry.id,
                role="user",
                text="Older question",
                created_at=datetime.now() - timedelta(minutes=30),
            ),
            Message(
                customer_id=customer.id,
                enquiry_id=enquiry.id,
                role="user",
                text="Latest compatibility question",
                created_at=datetime.now() - timedelta(minutes=5),
            ),
        ])
        self.db.commit()

    def tearDown(self):
        self.db.close()
        Base.metadata.drop_all(self.engine)
        self.engine.dispose()

    def test_read_only_tools_return_current_erp_records(self):
        stock = execute_admin_tool(self.db, "list_low_stock", {"limit": 10})
        orders = execute_admin_tool(self.db, "list_pending_orders", {})
        enquiries = execute_admin_tool(self.db, "list_open_enquiries", {})

        self.assertEqual(
            {item["sku"] for item in stock["items"]},
            {"SKU-LOW", "SKU-OUT"},
        )
        self.assertEqual(orders["total"], 1)
        self.assertEqual(orders["orders"][0]["customer"], "Sample Buyer")
        self.assertEqual(orders["orders"][0]["total"], 100)
        self.assertEqual(enquiries["total"], 1)
        self.assertEqual(
            enquiries["enquiries"][0]["latest_message"],
            "Latest compatibility question",
        )

    def test_customer_activity_tool_uses_existing_report_metrics(self):
        activity = execute_admin_tool(
            self.db,
            "get_recent_customer_activity",
            {},
        )

        self.assertEqual(activity["customers"][0]["customer"], "Sample Buyer")
        self.assertEqual(activity["customers"][0]["revenue"], 150)

    def test_stock_search_and_summary_cover_existing_inventory_questions(self):
        matches = execute_admin_tool(
            self.db,
            "search_stock",
            {"query": "SKU-LOW"},
        )
        summary = execute_admin_tool(self.db, "get_stock_summary", {})

        self.assertEqual(matches["total"], 1)
        self.assertEqual(matches["items"][0]["selling_price"], 12)
        self.assertEqual(summary["active_skus"], 3)
        self.assertEqual(summary["out_of_stock"], 1)
        self.assertEqual(summary["low_stock"], 1)
        self.assertEqual(summary["in_stock"], 1)
        self.assertEqual(summary["stock_retail_value"], 268)

    def test_recent_orders_can_filter_status(self):
        orders = execute_admin_tool(
            self.db,
            "list_recent_orders",
            {"status": "delivered"},
        )

        self.assertEqual(orders["total"], 1)
        self.assertEqual(orders["orders"][0]["status"], "delivered")

    def test_tool_arguments_and_unknown_write_tools_are_rejected(self):
        with self.assertRaisesRegex(AgentToolError, "limit must be"):
            execute_admin_tool(self.db, "list_pending_orders", {"limit": True})
        with self.assertRaisesRegex(AgentToolError, "Unsupported order status"):
            execute_admin_tool(self.db, "list_recent_orders", {"status": []})
        with self.assertRaisesRegex(AgentToolError, "Unknown tool"):
            execute_admin_tool(self.db, "confirm_order", {"order_id": 1})

    def test_agent_returns_tool_evidence_and_does_not_write(self):
        responses = [
            {
                "provider": "anthropic",
                "stop_reason": "tool_use",
                "text": "",
                "tool_calls": [{
                    "id": "tool-1",
                    "name": "list_low_stock",
                    "input": {"limit": 5},
                }],
                "assistant_message": {
                    "role": "assistant",
                    "content": [{
                        "type": "tool_use",
                        "id": "tool-1",
                        "name": "list_low_stock",
                        "input": {"limit": 5},
                    }],
                },
            },
            {
                "provider": "anthropic",
                "stop_reason": "end_turn",
                "text": "SKU-LOW and SKU-OUT need attention.",
                "tool_calls": [],
                "assistant_message": {"role": "assistant", "content": []},
            },
        ]
        with patch("app.admin_agent.chat_with_tools", side_effect=responses) as chat:
            answer = run_admin_agent(self.db, "What stock needs attention?")

        self.assertIn("SKU-LOW", answer["reply"])
        self.assertEqual(answer["evidence"][0]["tool"], "list_low_stock")
        tool_result = chat.call_args_list[1].args[1][2]["content"][0]
        self.assertEqual(tool_result["type"], "tool_result")
        self.assertIn("SKU-OUT", tool_result["content"])

        order = self.db.query(Order).filter(Order.status == "pending").one()
        self.assertEqual(order.status, "pending")

    def test_unknown_tool_is_not_executed_and_model_gets_error(self):
        responses = [
            {
                "provider": "anthropic",
                "stop_reason": "tool_use",
                "text": "",
                "tool_calls": [{
                    "id": "tool-write",
                    "name": "confirm_order",
                    "input": {"order_id": 1},
                }],
                "assistant_message": {
                    "role": "assistant",
                    "content": [{
                        "type": "tool_use",
                        "id": "tool-write",
                        "name": "confirm_order",
                        "input": {"order_id": 1},
                    }],
                },
            },
            {
                "provider": "anthropic",
                "stop_reason": "end_turn",
                "text": "I cannot change orders.",
                "tool_calls": [],
                "assistant_message": {"role": "assistant", "content": []},
            },
        ]
        with patch("app.admin_agent.chat_with_tools", side_effect=responses) as chat:
            answer = run_admin_agent(self.db, "Confirm order 1.")

        self.assertEqual(answer["evidence"], [])
        error_result = chat.call_args_list[1].args[1][2]["content"][0]
        self.assertTrue(error_result["is_error"])
        self.assertIn("Unknown tool", error_result["content"])
        order = self.db.query(Order).filter(Order.status == "pending").one()
        self.assertEqual(order.status, "pending")

    def test_groq_agent_returns_tool_results_in_provider_format(self):
        responses = [
            {
                "provider": "groq",
                "stop_reason": "tool_use",
                "text": "",
                "tool_calls": [{
                    "id": "call-2",
                    "name": "list_pending_orders",
                    "input": {},
                }],
                "assistant_message": {
                    "role": "assistant",
                    "content": None,
                    "tool_calls": [{
                        "id": "call-2",
                        "type": "function",
                        "function": {
                            "name": "list_pending_orders",
                            "arguments": "{}",
                        },
                    }],
                },
            },
            {
                "provider": "groq",
                "stop_reason": "end_turn",
                "text": "There is one pending order.",
                "tool_calls": [],
                "assistant_message": {"role": "assistant", "content": "Done."},
            },
        ]
        with patch("app.admin_agent.chat_with_tools", side_effect=responses) as chat:
            answer = run_admin_agent(self.db, "List pending orders.")

        self.assertIn("one pending order", answer["reply"])
        tool_result = chat.call_args_list[1].args[1][2]
        self.assertEqual(tool_result["role"], "tool")
        self.assertEqual(tool_result["tool_call_id"], "call-2")


if __name__ == "__main__":
    unittest.main()
