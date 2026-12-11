import hashlib, math, re
import httpx
from .config import settings as s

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
