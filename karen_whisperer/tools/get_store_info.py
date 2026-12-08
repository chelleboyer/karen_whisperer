"""Store info tool — calls the Retail Assistant API.

Enables the LLM to get store configuration, hours, categories, and
product counts so it can orient the conversation.
"""

import logging
import os
from typing import Any, Dict

import httpx

from reachy_mini_conversation_app.tools.core_tools import Tool, ToolDependencies

logger = logging.getLogger(__name__)

RETAIL_API_URL = os.getenv("RETAIL_API_URL", "http://localhost:8080")
_TIMEOUT = float(os.getenv("RETAIL_API_TIMEOUT", "5"))


class GetStoreInfoTool(Tool):
    """Get store information, hours, and layout."""

    name = "get_store_info"
    description = (
        "Get store information including hours, product categories, and layout. "
        "Use when customers ask about store hours, what you carry, "
        "or when you need general store context."
    )

    parameters_schema = {
        "type": "object",
        "properties": {},
        "required": [],
    }

    async def __call__(
        self,
        deps: ToolDependencies,
        **kwargs: Any,
    ) -> Dict[str, Any]:
        """Fetch store info from the Retail Assistant.

        Args:
            deps: Tool dependencies

        Returns:
            Dict with store_id, name, hours, categories, product_count, etc.
        """
        try:
            async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
                resp = await client.get(f"{RETAIL_API_URL}/api/store/info")
                resp.raise_for_status()
                return resp.json()

        except httpx.ConnectError:
            logger.warning("Retail Assistant not reachable at %s", RETAIL_API_URL)
            return {
                "error": "service_unavailable",
                "message": "I can't reach store details right now, but I can still help with general questions!",
                "hours": "We're open 24/7",
            }
        except Exception as e:
            logger.error("get_store_info failed: %s", e, exc_info=True)
            return {
                "error": str(e),
                "message": "Something went wrong fetching store info.",
            }
