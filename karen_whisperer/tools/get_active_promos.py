"""Active promotions tool — calls the Retail Assistant API.

Enables the LLM to fetch current deals and promotions, optionally
filtered by a specific product SKU.
"""

import logging
import os
from typing import Any, Dict, Optional

import httpx

from reachy_mini_conversation_app.tools.core_tools import Tool, ToolDependencies

logger = logging.getLogger(__name__)

RETAIL_API_URL = os.getenv("RETAIL_API_URL", "http://localhost:8080")
_TIMEOUT = float(os.getenv("RETAIL_API_TIMEOUT", "5"))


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
        self,
        deps: ToolDependencies,
        product_sku: Optional[str] = None,
        limit: int = 3,
        **kwargs: Any,
    ) -> Dict[str, Any]:
        """Fetch active promotions from the Retail Assistant.

        Args:
            deps: Tool dependencies
            product_sku: Optional SKU to filter by
            limit: Max promos to return

        Returns:
            Dict with promos list and count.
        """
        try:
            params: Dict[str, Any] = {"limit": limit}
            if product_sku:
                params["product_sku"] = product_sku

            async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
                resp = await client.get(
                    f"{RETAIL_API_URL}/api/promos/active",
                    params=params,
                )
                resp.raise_for_status()
                data = resp.json()

            promos = data.get("promos", [])
            if not promos:
                return {
                    "has_promos": False,
                    "message": "No active promotions right now.",
                    "promos": [],
                }

            return {
                "has_promos": True,
                "promo_count": len(promos),
                "promos": promos,
            }

        except httpx.ConnectError:
            logger.warning("Retail Assistant not reachable at %s", RETAIL_API_URL)
            return {
                "has_promos": False,
                "message": "I can't check our deals right now, but I'm happy to help with anything else!",
                "error": "service_unavailable",
            }
        except Exception as e:
            logger.error("get_active_promos failed: %s", e, exc_info=True)
            return {
                "has_promos": False,
                "message": "Something went wrong checking promotions.",
                "error": str(e),
            }
