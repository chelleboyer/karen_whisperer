"""Product lookup tool — calls the Retail Assistant API.

Enables the LLM to search for products by name, SKU, or description.
The Retail Assistant service must be running at RETAIL_API_URL.
"""

import logging
import os
from typing import Any, Dict

import httpx

from reachy_mini_conversation_app.tools.core_tools import Tool, ToolDependencies

logger = logging.getLogger(__name__)

RETAIL_API_URL = os.getenv("RETAIL_API_URL", "http://localhost:8080")
_TIMEOUT = float(os.getenv("RETAIL_API_TIMEOUT", "5"))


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
        self,
        deps: ToolDependencies,
        query: str,
        max_results: int = 3,
        **kwargs: Any,
    ) -> Dict[str, Any]:
        """Search the Retail Assistant product catalog.

        Args:
            deps: Tool dependencies (reachy_mini, movement_manager, etc.)
            query: Search query string
            max_results: Max results to return

        Returns:
            Dict with products list, count, search_time, and cache_hit flag.
        """
        try:
            async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
                resp = await client.get(
                    f"{RETAIL_API_URL}/api/products/search",
                    params={"q": query, "limit": max_results},
                )
                resp.raise_for_status()
                data = resp.json()

            products = data.get("products", [])
            if not products:
                return {
                    "found": False,
                    "message": f"No products found matching '{query}'.",
                    "products": [],
                }

            return {
                "found": True,
                "product_count": len(products),
                "products": products,
                "search_time_ms": data.get("search_time_ms"),
                "cache_hit": data.get("cache_hit", False),
            }

        except httpx.ConnectError:
            logger.warning("Retail Assistant not reachable at %s", RETAIL_API_URL)
            return {
                "found": False,
                "message": "I'm having trouble looking that up right now. Let me try to help from memory.",
                "error": "service_unavailable",
            }
        except Exception as e:
            logger.error("lookup_product failed: %s", e, exc_info=True)
            return {
                "found": False,
                "message": "Something went wrong looking that up. Let me try to help another way.",
                "error": str(e),
            }
