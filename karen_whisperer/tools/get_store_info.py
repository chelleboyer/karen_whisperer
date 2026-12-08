"""Store info tool: fetches store details (hours, categories, product counts) from the retail backend."""

from typing import Any

from reachy_mini_conversation_app.tools.core_tools import Tool, ToolDependencies

from karen_whisperer.retail_api import SERVICE_UNAVAILABLE, get_json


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

    async def __call__(self, deps: ToolDependencies, **kwargs: Any) -> dict[str, Any]:
        """Return the backend's store description unchanged, or an error with a message. No facts are invented."""
        data = await get_json("/api/store/info")

        if "error" in data:
            if data["error"] == SERVICE_UNAVAILABLE:
                message = "I can't reach store details right now, but I can still help with general questions!"
            else:
                message = "Something went wrong fetching store info."
            return {"error": data["error"], "message": message}
        return data
