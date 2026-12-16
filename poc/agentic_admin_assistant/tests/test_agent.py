import unittest

from agentic_admin_assistant.agent import AgentError, MAX_TOOL_ROUNDS, run_agent


class FakeClient:
    def __init__(self, responses):
        self.responses = iter(responses)
        self.messages = []

    def create_message(self, messages):
        self.messages.append(messages)
        return next(self.responses)


class AgentTests(unittest.TestCase):
    def test_runs_tool_and_returns_evidence(self):
        client = FakeClient([
            {
                "stop_reason": "tool_use",
                "content": [{
                    "type": "tool_use",
                    "id": "tool-1",
                    "name": "list_low_stock",
                    "input": {},
                }],
            },
            {"stop_reason": "end_turn", "content": [{"type": "text", "text": "SYN-101 and SYN-102 need attention."}]},
        ])

        result = run_agent(client, "Which items are low?")

        self.assertIn("SYN-101", result["answer"])
        self.assertEqual(result["evidence"][0]["tool"], "list_low_stock")
        self.assertEqual(result["evidence"][0]["result"]["count"], 2)
        tool_result = client.messages[1][2]["content"][0]
        self.assertEqual(tool_result["type"], "tool_result")
        self.assertIn('"count": 2', tool_result["content"])

    def test_unknown_tool_is_reported_to_model_not_executed(self):
        client = FakeClient([
            {
                "stop_reason": "tool_use",
                "content": [{
                    "type": "tool_use",
                    "id": "tool-1",
                    "name": "delete_order",
                    "input": {"order_id": 701},
                }],
            },
            {"stop_reason": "end_turn", "content": [{"type": "text", "text": "I cannot change orders."}]},
        ])

        result = run_agent(client, "Delete order 701")

        self.assertEqual(result["evidence"], [])
        tool_result = client.messages[1][2]["content"][0]
        self.assertTrue(tool_result["is_error"])
        self.assertIn("Unknown tool", tool_result["content"])

    def test_blank_question_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "cannot be blank"):
            run_agent(FakeClient([]), "  ")

    def test_tool_round_limit_is_enforced(self):
        call = {
            "stop_reason": "tool_use",
            "content": [{
                "type": "tool_use",
                "id": "tool-1",
                "name": "list_low_stock",
                "input": {},
            }],
        }
        client = FakeClient([call] * (MAX_TOOL_ROUNDS + 1))

        with self.assertRaisesRegex(AgentError, "exceeded the limit"):
            run_agent(client, "Keep checking stock")


if __name__ == "__main__":
    unittest.main()
