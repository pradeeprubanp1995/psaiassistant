import argparse
import json
import os
import sys
from urllib.error import URLError

from .agent import AgentError, AnthropicMessagesClient, run_agent


def main() -> int:
    parser = argparse.ArgumentParser(description="Ask the read-only admin assistant.")
    parser.add_argument("--question", help="Question to ask the assistant.")
    args = parser.parse_args()

    api_key = os.environ.get("ANTHROPIC_API_KEY", "").strip()
    model = os.environ.get("ANTHROPIC_MODEL", "").strip()
    if not api_key or not model:
        parser.error("Set ANTHROPIC_API_KEY and ANTHROPIC_MODEL before running.")

    client = AnthropicMessagesClient(api_key=api_key, model=model)
    while True:
        question = args.question
        if question is None:
            try:
                question = input("Question (blank to quit): ").strip()
            except EOFError:
                return 0
            if not question:
                return 0

        try:
            result = run_agent(client, question)
        except (AgentError, URLError) as error:
            print(f"Assistant request failed: {error}", file=sys.stderr)
            return 1

        print(f"\nAssistant:\n{result['answer']}")
        print("\nSupporting tool data:")
        if result["evidence"]:
            for entry in result["evidence"]:
                print(f"- {entry['tool']}: {json.dumps(entry['result'], ensure_ascii=False)}")
        else:
            print("- No tools were used.")

        if args.question is not None:
            return 0
        question = None


if __name__ == "__main__":
    raise SystemExit(main())
