import unittest

from agentic_admin_assistant.tools import ToolError, execute_tool


class ToolTests(unittest.TestCase):
    def test_low_stock_includes_zero_and_at_reorder_level(self):
        result = execute_tool("list_low_stock", {})

        self.assertEqual(result["count"], 2)
        self.assertEqual({item["sku"] for item in result["items"]}, {"SYN-101", "SYN-102"})

    def test_pending_orders_are_filtered_and_limited(self):
        result = execute_tool("list_pending_orders", {"limit": 1})

        self.assertEqual(result["count"], 1)
        self.assertEqual(result["orders"][0]["status"], "pending")

    def test_open_enquiries_exclude_closed(self):
        result = execute_tool("list_open_enquiries", {})

        self.assertEqual(result["count"], 2)
        self.assertTrue(all(item["status"] != "closed" for item in result["enquiries"]))

    def test_write_tool_is_not_available(self):
        with self.assertRaisesRegex(ToolError, "Unknown tool"):
            execute_tool("confirm_order", {"order_id": 701})

    def test_invalid_limit_is_rejected(self):
        with self.assertRaisesRegex(ToolError, "limit must be an integer"):
            execute_tool("list_pending_orders", {"limit": 0})


if __name__ == "__main__":
    unittest.main()
