"""Active promotions tool: fetches current deals from the retail backend, optionally for one product SKU."""

from typing import Any

from reachy_mini_conversation_app.tools.core_tools import Tool, ToolDependencies

from karen_whisperer.retail_api import SERVICE_UNAVAILABLE, clamp, get_json


MIN_PROMOS, MAX_PROMOS = 1, 10  # the backend answers 422 to a limit outside this range


class GetActivePromosTool(Tool):
    """Get currently active promotions and deals."""

    name = "get_active_promos"
    description = (
        "Get current active promotions and deals. Optionally filter by product SKU. "
        "Use when greeting customers, when they ask about deals, "
        "or after a product lookup to mention relevant promotions."
    )

    parameters_schema = {
        "type": "object",
        "properties": {
            "product_sku": {
                "type": "string",
                "description": "Optional product SKU to filter promotions for a specific product",
            },
            "limit": {
                "type": "integer",
                "description": "Maximum number of promos to return (default: 3)",
                "default": 3,
            },
        },
        "required": [],
    }

    async def __call__(
        self, deps: ToolDependencies, product_sku: str | None = None, limit: int = 3, **kwargs: Any
    ) -> dict[str, Any]:
        """Return the active promotions, or ``has_promos: False`` with a message and, on failure, an error."""
        params: dict[str, Any] = {"limit": clamp(limit, MIN_PROMOS, MAX_PROMOS, default=3)}
        if product_sku:
            params["product_sku"] = product_sku
        data = await get_json("/api/promos/active", params)

        if "error" in data:
            if data["error"] == SERVICE_UNAVAILABLE:
                message = "I can't check our deals right now, but I'm happy to help with anything else!"
            else:
                message = "Something went wrong checking promotions."
            return {"has_promos": False, "message": message, "error": data["error"]}

        promos = data.get("promos") or []
        if not promos:
            return {"has_promos": False, "message": "No active promotions right now.", "promos": []}
        return {"has_promos": True, "promo_count": len(promos), "promos": promos}
