"""Product lookup tool: searches the retail backend's catalog by name, SKU, category or description."""

from typing import Any

from reachy_mini_conversation_app.tools.core_tools import Tool, ToolDependencies

from karen_whisperer.retail_api import SERVICE_UNAVAILABLE, clamp, get_json


MIN_RESULTS, MAX_RESULTS = 1, 20  # the backend answers 422 to a limit outside this range


class LookupProductTool(Tool):
    """Search for a product in the store catalog."""

    name = "lookup_product"
    description = (
        "Search for a product by name, SKU, category, or description. "
        "Use when a customer asks where something is, how much it costs, "
        "or if you carry a particular item."
    )

    parameters_schema = {
        "type": "object",
        "properties": {
            "query": {
                "type": "string",
                "description": "Product search query (e.g., 'diesel fuel', 'energy drinks', 'FUEL-DEF-001')",
            },
            "max_results": {
                "type": "integer",
                "description": "Maximum number of results to return (default: 3)",
                "default": 3,
            },
        },
        "required": ["query"],
    }

    async def __call__(
        self, deps: ToolDependencies, query: str, max_results: int = 3, **kwargs: Any
    ) -> dict[str, Any]:
        """Return the matching products, or ``found: False`` with a message and, on failure, an error."""
        limit = clamp(max_results, MIN_RESULTS, MAX_RESULTS, default=3)
        data = await get_json("/api/products/search", {"q": query, "limit": limit})

        if "error" in data:
            if data["error"] == SERVICE_UNAVAILABLE:
                message = "I'm having trouble looking that up right now. Let me try to help from memory."
            else:
                message = "Something went wrong looking that up. Let me try to help another way."
            return {"found": False, "message": message, "error": data["error"]}

        products = data.get("products") or []
        if not products:
            return {"found": False, "message": f"No products found matching '{query}'.", "products": []}
        return {
            "found": True,
            "product_count": len(products),
            "products": products,
            "search_time_ms": data.get("search_time_ms"),
            "cache_hit": data.get("cache_hit", False),
        }
