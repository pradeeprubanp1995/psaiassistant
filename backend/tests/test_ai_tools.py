import unittest
from unittest.mock import Mock, patch

from app import ai


class AIToolCallTests(unittest.TestCase):
    def test_anthropic_tool_calls_are_normalized(self):
        response = Mock()
        response.json.return_value = {
            "stop_reason": "tool_use",
            "content": [{
                "type": "tool_use",
                "id": "call-1",
                "name": "list_low_stock",
                "input": {"limit": 5},
            }],
        }
        with patch.object(ai.s, "llm_provider", "anthropic"), \
                patch.object(ai.s, "anthropic_api_key", "test-key"), \
                patch.object(ai.httpx, "post", return_value=response) as post:
            result = ai.chat_with_tools(
                "system",
                [{"role": "user", "content": "low stock?"}],
                [{"name": "list_low_stock", "description": "list", "input_schema": {"type": "object"}}],
            )

        self.assertEqual(result["stop_reason"], "tool_use")
        self.assertEqual(result["tool_calls"][0]["input"], {"limit": 5})
        self.assertEqual(post.call_args.kwargs["headers"]["x-api-key"], "test-key")
        self.assertEqual(post.call_args.kwargs["json"]["tools"][0]["name"], "list_low_stock")

    def test_groq_tool_calls_are_normalized(self):
        response = Mock()
        response.json.return_value = {
            "choices": [{
                "finish_reason": "tool_calls",
                "message": {
                    "role": "assistant",
                    "content": None,
                    "tool_calls": [{
                        "id": "call-2",
                        "type": "function",
                        "function": {
                            "name": "list_pending_orders",
                            "arguments": '{"limit":3}',
                        },
                    }],
                },
            }],
        }
        with patch.object(ai.s, "llm_provider", "groq"), \
                patch.object(ai.s, "groq_api_key", "test-key"), \
                patch.object(ai.s, "groq_model", "test-model"), \
                patch.object(ai.httpx, "post", return_value=response) as post:
            result = ai.chat_with_tools(
                "system",
                [{"role": "user", "content": "pending?"}],
                [{"name": "list_pending_orders", "description": "list", "input_schema": {"type": "object"}}],
            )

        self.assertEqual(result["stop_reason"], "tool_use")
        self.assertEqual(result["tool_calls"][0]["input"], {"limit": 3})
        self.assertEqual(post.call_args.kwargs["json"]["tools"][0]["type"], "function")

    def test_missing_provider_key_raises_configuration_error(self):
        with patch.object(ai.s, "llm_provider", "anthropic"), \
                patch.object(ai.s, "anthropic_api_key", ""):
            with self.assertRaisesRegex(ai.AIConfigurationError, "ANTHROPIC_API_KEY"):
                ai.chat_with_tools("system", [], [])

    def test_invalid_groq_arguments_raise_response_error(self):
        response = Mock()
        response.json.return_value = {
            "choices": [{
                "finish_reason": "tool_calls",
                "message": {
                    "role": "assistant",
                    "tool_calls": [{
                        "id": "call-1",
                        "function": {"name": "list_low_stock", "arguments": "not json"},
                    }],
                },
            }],
        }
        with patch.object(ai.s, "llm_provider", "groq"), \
                patch.object(ai.s, "groq_api_key", "test-key"), \
                patch.object(ai.httpx, "post", return_value=response):
            with self.assertRaisesRegex(ai.AIResponseError, "invalid tool response"):
                ai.chat_with_tools(
                    "system",
                    [],
                    [{"name": "list_low_stock", "description": "list", "input_schema": {"type": "object"}}],
                )


if __name__ == "__main__":
    unittest.main()
