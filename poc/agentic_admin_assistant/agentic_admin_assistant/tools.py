import json


SAMPLE_DATA = {
    "stock": [
        {"sku": "SYN-101", "name": "Sample Filter A", "brand": "Sample Brand", "available": 3, "reorder_level": 5},
        {"sku": "SYN-102", "name": "Sample Belt B", "brand": "Demo Parts", "available": 0, "reorder_level": 4},
        {"sku": "SYN-103", "name": "Sample Pump C", "brand": "Sample Brand", "available": 18, "reorder_level": 6},
    ],
    "orders": [
        {"id": 701, "customer": "Sample Buyer A", "status": "pending", "total": 2450, "items": ["SYN-101 x 2"]},
        {"id": 702, "customer": "Sample Buyer B", "status": "confirmed", "total": 850, "items": ["SYN-103 x 1"]},
        {"id": 703, "customer": "Sample Buyer C", "status": "pending", "total": 1200, "items": ["SYN-102 x 1"]},
    ],
    "enquiries": [
        {"id": 901, "status": "needs_human", "topic": "Asked for a product compatibility check"},
        {"id": 902, "status": "new", "topic": "Requested a callback about availability"},
        {"id": 903, "status": "closed", "topic": "Sample enquiry already resolved"},
    ],
}


TOOL_DEFINITIONS = [
    {
        "name": "list_low_stock",
        "description": "List active sample stock items at or below their reorder level, including zero availability.",
        "input_schema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "list_pending_orders",
        "description": "List pending sample orders, with a maximum result count of 10.",
        "input_schema": {
            "type": "object",
            "properties": {"limit": {"type": "integer", "minimum": 1, "maximum": 10}},
            "additionalProperties": False,
        },
    },
    {
        "name": "list_open_enquiries",
        "description": "List sample enquiries that are new or need human follow-up, with a maximum result count of 10.",
        "input_schema": {
            "type": "object",
            "properties": {"limit": {"type": "integer", "minimum": 1, "maximum": 10}},
            "additionalProperties": False,
        },
    },
]


class ToolError(ValueError):
    """Raised when a tool request is outside the POC's read-only allowlist."""


def _limit(arguments: dict) -> int:
    if set(arguments) - {"limit"}:
        raise ToolError("only the limit argument is supported")
    limit = arguments.get("limit", 10)
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 10:
        raise ToolError("limit must be an integer from 1 to 10")
    return limit


def execute_tool(name: str, arguments: dict) -> dict:
    if not isinstance(arguments, dict):
        raise ToolError("tool input must be an object")

    if name == "list_low_stock":
        if arguments:
            raise ToolError("list_low_stock does not accept arguments")
        items = [
            item.copy()
            for item in SAMPLE_DATA["stock"]
            if item["available"] <= item["reorder_level"]
        ]
        return {"items": items, "count": len(items)}

    if name == "list_pending_orders":
        limit = _limit(arguments)
        orders = [
            order.copy()
            for order in SAMPLE_DATA["orders"]
            if order["status"] == "pending"
        ][:limit]
        return {"orders": orders, "count": len(orders)}

    if name == "list_open_enquiries":
        limit = _limit(arguments)
        enquiries = [
            enquiry.copy()
            for enquiry in SAMPLE_DATA["enquiries"]
            if enquiry["status"] in {"new", "needs_human"}
        ][:limit]
        return {"enquiries": enquiries, "count": len(enquiries)}

    raise ToolError(f"Unknown tool: {name}")


def tool_result_json(result: dict) -> str:
    return json.dumps(result, ensure_ascii=False)
