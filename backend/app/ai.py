import hashlib, json, math, re
import httpx
from .config import settings as s


class AIConfigurationError(RuntimeError):
    pass


class AIResponseError(RuntimeError):
    pass


def _fallback_embed(text: str, dim: int = 256) -> list[float]:
    v = [0.0] * dim
    for w in re.findall(r"\w+", text.lower()):
        v[int(hashlib.md5(w.encode()).hexdigest(), 16) % dim] += 1
    n = math.sqrt(sum(x * x for x in v)) or 1
    return [x / n for x in v]

def embed(texts: list[str]) -> list[list[float]]:
    if not s.embed_api_key:
        return [_fallback_embed(t) for t in texts]
    r = httpx.post(f"{s.embed_base_url}/embeddings", timeout=60,
                   headers={"Authorization": f"Bearer {s.embed_api_key}"},
                   json={"model": s.embed_model, "input": texts})
    r.raise_for_status()
    return [d["embedding"] for d in r.json()["data"]]

def _chat_anthropic(system: str, messages: list[dict], max_tokens: int) -> str:
    r = httpx.post("https://api.anthropic.com/v1/messages", timeout=60,
                   headers={"x-api-key": s.anthropic_api_key, "anthropic-version": "2023-06-01"},
                   json={"model": s.llm_model, "max_tokens": max_tokens, "system": system, "messages": messages})
    if r.status_code >= 400:
        print(f"[anthropic api error] {r.status_code}: {r.text}")
    r.raise_for_status()
    return r.json()["content"][0]["text"]

def _chat_groq(system: str, messages: list[dict], max_tokens: int) -> str:
    # Groq exposes an OpenAI-compatible endpoint: system goes inside the messages list,
    # not as a separate top-level field like Anthropic's API.
    r = httpx.post("https://api.groq.com/openai/v1/chat/completions", timeout=60,
                   headers={"Authorization": f"Bearer {s.groq_api_key}"},
                   json={"model": s.groq_model, "max_tokens": max_tokens,
                         "messages": [{"role": "system", "content": system}, *messages]})
    if r.status_code >= 400:
        print(f"[groq api error] {r.status_code}: {r.text}")
    r.raise_for_status()
    return r.json()["choices"][0]["message"]["content"]

def chat(system: str, messages: list[dict], max_tokens: int = 700) -> str:
    provider = s.llm_provider.lower()
    if provider == "groq":
        if not s.groq_api_key:
            return '{"reply": "AI is not configured yet.", "action": null}'
        return _chat_groq(system, messages, max_tokens)
    if not s.anthropic_api_key:
        return '{"reply": "AI is not configured yet.", "action": null}'
    return _chat_anthropic(system, messages, max_tokens)


def _chat_anthropic_with_tools(
    system: str,
    messages: list[dict],
    tools: list[dict],
    max_tokens: int,
) -> dict:
    response = httpx.post(
        "https://api.anthropic.com/v1/messages",
        timeout=60,
        headers={
            "x-api-key": s.anthropic_api_key,
            "anthropic-version": "2023-06-01",
        },
        json={
            "model": s.llm_model,
            "max_tokens": max_tokens,
            "system": system,
            "messages": messages,
            "tools": tools,
        },
    )
    response.raise_for_status()
    try:
        payload = response.json()
    except ValueError as error:
        raise AIResponseError("Anthropic returned invalid JSON") from error
    if not isinstance(payload, dict):
        raise AIResponseError("Anthropic returned an invalid tool response")
    content = payload.get("content")
    if not isinstance(content, list):
        raise AIResponseError("Anthropic returned an invalid tool response")

    tool_calls = []
    for block in content:
        if not isinstance(block, dict) or block.get("type") != "tool_use":
            continue
        tool_input = block.get("input")
        if not isinstance(tool_input, dict):
            raise AIResponseError("Anthropic returned invalid tool input")
        tool_calls.append({
            "id": block.get("id"),
            "name": block.get("name"),
            "input": tool_input,
        })

    stop_reason = payload.get("stop_reason")
    return {
        "provider": "anthropic",
        "stop_reason": {
            "tool_use": "tool_use",
            "end_turn": "end_turn",
        }.get(stop_reason, stop_reason),
        "text": "\n".join(
            block["text"]
            for block in content
            if isinstance(block, dict)
            and block.get("type") == "text"
            and isinstance(block.get("text"), str)
        ).strip(),
        "tool_calls": tool_calls,
        "assistant_message": {"role": "assistant", "content": content},
    }


def _chat_groq_with_tools(
    system: str,
    messages: list[dict],
    tools: list[dict],
    max_tokens: int,
) -> dict:
    provider_tools = [
        {
            "type": "function",
            "function": {
                "name": tool["name"],
                "description": tool["description"],
                "parameters": tool["input_schema"],
            },
        }
        for tool in tools
    ]
    response = httpx.post(
        "https://api.groq.com/openai/v1/chat/completions",
        timeout=60,
        headers={"Authorization": f"Bearer {s.groq_api_key}"},
        json={
            "model": s.groq_model,
            "max_tokens": max_tokens,
            "messages": [{"role": "system", "content": system}, *messages],
            "tools": provider_tools,
            "tool_choice": "auto",
        },
    )
    response.raise_for_status()
    try:
        payload = response.json()
    except ValueError as error:
        raise AIResponseError("Groq returned invalid JSON") from error
    if not isinstance(payload, dict):
        raise AIResponseError("Groq returned an invalid tool response")
    try:
        choice = payload["choices"][0]
        message = choice["message"]
        if not isinstance(message, dict):
            raise TypeError("message must be an object")
        raw_tool_calls = message.get("tool_calls") or []
        if not isinstance(raw_tool_calls, list):
            raise TypeError("tool_calls must be a list")
        tool_calls = []
        for tool_call in raw_tool_calls:
            function = tool_call["function"]
            tool_input = json.loads(function["arguments"])
            if not isinstance(tool_input, dict):
                raise TypeError("tool input must be an object")
            tool_calls.append({
                "id": tool_call.get("id"),
                "name": function["name"],
                "input": tool_input,
            })
        finish_reason = choice.get("finish_reason")
    except (IndexError, KeyError, TypeError, json.JSONDecodeError) as error:
        raise AIResponseError("Groq returned an invalid tool response") from error

    return {
        "provider": "groq",
        "stop_reason": {
            "tool_calls": "tool_use",
            "stop": "end_turn",
        }.get(finish_reason, finish_reason),
        "text": message.get("content") or "",
        "tool_calls": tool_calls,
        "assistant_message": message,
    }


def chat_with_tools(
    system: str,
    messages: list[dict],
    tools: list[dict],
    max_tokens: int = 1000,
) -> dict:
    provider = s.llm_provider.lower()
    if provider == "groq":
        if not s.groq_api_key:
            raise AIConfigurationError("AI is not configured. Set GROQ_API_KEY.")
        return _chat_groq_with_tools(system, messages, tools, max_tokens)
    if not s.anthropic_api_key:
        raise AIConfigurationError("AI is not configured. Set ANTHROPIC_API_KEY.")
    return _chat_anthropic_with_tools(system, messages, tools, max_tokens)
