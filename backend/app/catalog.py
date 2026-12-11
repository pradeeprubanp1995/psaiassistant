import json
import re

from .ai import chat
from .config import settings


class CatalogExtractionError(ValueError):
    pass


class CatalogExtractionUnavailable(CatalogExtractionError):
    pass


class AssistantAnswerError(ValueError):
    pass


CATALOG_EXTRACTION_SYSTEM = """Extract product and service catalog entries from the PDF text.
Return ONLY JSON with this shape:
{"items":[{"kind":"product|service","name":"...","description":"...","price":null,"stock_quantity":null,"stock_unit":"units"}]}
Rules:
- Use only facts present in the PDF.
- Keep names concise and descriptions factual.
- Use a number or null for price and stock_quantity.
- stock_quantity must be null for services.
- Never invent missing values.
- Ignore headings, legal text, and unrelated prose."""


ASSISTANT_SYSTEM = """You are a product and service assistant for this business.
Answer ONLY from the CATALOG and PDF CONTEXT below.
If the answer is not clearly supported, set needs_human to true and say that a staff member will follow up.
Never invent prices, stock, availability, specifications, or policies.
Reply briefly and politely in the user's language.
Return ONLY JSON: {{"reply":"...","needs_human":true|false}}

CATALOG:
{catalog}

PDF CONTEXT:
{pdf_context}

SELECTED ITEM:
{selected_item}"""


ERP_ASSISTANT_SYSTEM = """You are the ERP assistant for this business.
Answer ONLY from the live ERP context below. Never invent stock, prices, orders, customers, or policies.
Use the user's language: Tamil, English, or Tanglish. Keep replies brief and useful.
For customer scope, discuss only that customer's orders and public stock. Never expose another customer's data.
Never discuss reports, sales, customer rankings, or other users with customer scope.
For admin scope, discuss all stock, sales, reports, customer activity, and order operations.
If the answer is not clearly supported, set needs_human to true and say that staff should verify it.
Return ONLY JSON: {{"reply":"...","needs_human":true|false}}

SCOPE:
{scope}

LIVE STOCK:
{stock_context}

ORDERS:
{order_context}

CATALOG:
{catalog_context}

PDF CONTEXT:
{pdf_context}

SELECTED ITEM:
{selected_item}"""


def _number_or_none(value):
    if value is None:
        return None
    if isinstance(value, bool):
        raise CatalogExtractionError("Numeric catalog fields cannot be booleans")
    try:
        number = float(value)
    except (TypeError, ValueError) as error:
        raise CatalogExtractionError("Catalog numeric fields must be numbers") from error
    if number < 0:
        raise CatalogExtractionError("Catalog numeric fields cannot be negative")
    return number


def extract_catalog_items(text: str) -> list[dict]:
    provider = settings.llm_provider.lower()
    if (
        provider == "groq" and not settings.groq_api_key
    ) or (
        provider != "groq" and not settings.anthropic_api_key
    ):
        raise CatalogExtractionUnavailable("AI is not configured for PDF catalog extraction")

    raw = chat(
        CATALOG_EXTRACTION_SYSTEM,
        [{"role": "user", "content": text[:12000]}],
        max_tokens=3000,
    )
    try:
        match = re.search(r"\{.*\}", raw, re.S)
        if match is None:
            raise ValueError("JSON object not found")
        payload = json.loads(match.group(0))
        entries = payload["items"]
        if not isinstance(entries, list):
            raise ValueError("items must be a list")
    except (json.JSONDecodeError, KeyError, TypeError, ValueError) as error:
        raise CatalogExtractionError("AI returned invalid catalog data") from error

    items = []
    for entry in entries:
        if not isinstance(entry, dict):
            raise CatalogExtractionError("Catalog entries must be objects")
        kind = entry.get("kind")
        name = str(entry.get("name") or "").strip()
        if kind not in {"product", "service"} or not name:
            raise CatalogExtractionError("Catalog entries require a valid kind and name")
        description = str(entry.get("description") or "").strip()
        price = _number_or_none(entry.get("price"))
        stock_quantity = _number_or_none(entry.get("stock_quantity"))
        if kind == "service":
            stock_quantity = None
        elif stock_quantity is not None and not stock_quantity.is_integer():
            raise CatalogExtractionError("Product stock quantity must be a whole number")
        stock_unit = str(entry.get("stock_unit") or "units").strip()[:40] or "units"
        items.append({
            "kind": kind,
            "name": name[:200],
            "description": description,
            "price": price,
            "stock_quantity": int(stock_quantity) if stock_quantity is not None else None,
            "stock_unit": stock_unit,
        })
    return items


def answer_catalog_question(
    text: str,
    catalog_context: str,
    pdf_context: str,
    selected_item: str,
) -> dict:
    provider = settings.llm_provider.lower()
    if (
        provider == "groq" and not settings.groq_api_key
    ) or (
        provider != "groq" and not settings.anthropic_api_key
    ):
        return {
            "reply": "AI is not configured yet. A staff member will follow up.",
            "needs_human": True,
        }

    raw = chat(
        ASSISTANT_SYSTEM.format(
            catalog=catalog_context or "(none)",
            pdf_context=pdf_context or "(none)",
            selected_item=selected_item or "(none)",
        ),
        [{"role": "user", "content": text}],
        max_tokens=1000,
    )
    try:
        match = re.search(r"\{.*\}", raw, re.S)
        if match is None:
            raise ValueError("JSON object not found")
        payload = json.loads(match.group(0))
        reply = payload["reply"]
        needs_human = payload["needs_human"]
        if not isinstance(reply, str) or not reply.strip():
            raise ValueError("reply must be a non-empty string")
        if not isinstance(needs_human, bool):
            raise ValueError("needs_human must be boolean")
    except (json.JSONDecodeError, KeyError, TypeError, ValueError) as error:
        raise AssistantAnswerError("AI returned invalid assistant data") from error
    return {"reply": reply.strip(), "needs_human": needs_human}


def answer_erp_question(
    text: str,
    *,
    scope: str,
    stock_context: str,
    order_context: str,
    catalog_context: str = "",
    pdf_context: str = "",
    selected_item: str = "",
) -> dict:
    provider = settings.llm_provider.lower()
    if (
        provider == "groq" and not settings.groq_api_key
    ) or (
        provider != "groq" and not settings.anthropic_api_key
    ):
        return {
            "reply": "AI is not configured yet. A staff member will follow up.",
            "needs_human": True,
        }

    raw = chat(
        ERP_ASSISTANT_SYSTEM.format(
            scope=scope,
            stock_context=stock_context or "(none)",
            order_context=order_context or "(none)",
            catalog_context=catalog_context or "(none)",
            pdf_context=pdf_context or "(none)",
            selected_item=selected_item or "(none)",
        ),
        [{"role": "user", "content": text}],
        max_tokens=1000,
    )
    try:
        match = re.search(r"\{.*\}", raw, re.S)
        if match is None:
            raise ValueError("JSON object not found")
        payload = json.loads(match.group(0))
        reply = payload["reply"]
        needs_human = payload["needs_human"]
        if not isinstance(reply, str) or not reply.strip():
            raise ValueError("reply must be a non-empty string")
        if not isinstance(needs_human, bool):
            raise ValueError("needs_human must be boolean")
    except (json.JSONDecodeError, KeyError, TypeError, ValueError) as error:
        raise AssistantAnswerError("AI returned invalid assistant data") from error
    return {"reply": reply.strip(), "needs_human": needs_human}
