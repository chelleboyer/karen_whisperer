"""Signal recording tool: stores a compact summary of an interaction so patterns can be detected over time."""

import logging
from typing import Any

from reachy_mini_conversation_app.tools.core_tools import Tool, ToolDependencies

from karen_whisperer.signals import utc_now, load_signals, save_signals


logger = logging.getLogger(__name__)


class RecordInteractionSignalTool(Tool):
    """Record a structured summary of one interaction, not the transcript."""

    name = "record_interaction_signal"
    description = (
        "Record a compact summary of a meaningful interaction. "
        "Call this after each substantive user interaction to track patterns over time. "
        "This helps detect if multiple people have similar issues or requests."
    )

    parameters_schema = {
        "type": "object",
        "properties": {
            "intent": {
                "type": "string",
                "description": "High-level user intent (e.g., product_search, directions, complaint, question)",
            },
            "entity": {
                "type": "string",
                "description": "Primary subject of interaction (e.g., specific product, location, topic)",
            },
            "resolved": {
                "type": "boolean",
                "description": "Whether you fully resolved the user's request",
            },
            "confidence": {
                "type": "number",
                "minimum": 0.0,
                "maximum": 1.0,
                "description": "Your confidence in the response quality (0.0 to 1.0)",
            },
            "sentiment": {
                "type": "string",
                "enum": ["positive", "neutral", "frustrated", "angry"],
                "description": "User's sentiment during interaction",
            },
        },
        "required": ["intent", "entity", "resolved", "confidence", "sentiment"],
    }

    async def __call__(
        self,
        deps: ToolDependencies,
        intent: str,
        entity: str,
        resolved: bool,
        confidence: float,
        sentiment: str,
        **kwargs: Any,
    ) -> dict[str, Any]:
        """Append one signal to the signal file. Returns an error instead of success when it was not saved."""
        try:
            signal = {
                "timestamp": utc_now().isoformat(),
                "intent": str(intent),
                "entity": str(entity),
                "resolved": bool(resolved),
                "confidence": float(confidence),
                "sentiment": str(sentiment),
            }
            signals = load_signals()
            signals.append(signal)
            save_signals(signals)
        except Exception as exc:
            logger.error("Could not record a signal for %r: %s", entity, exc)
            return {"success": False, "message": "Signal not recorded", "error": f"{type(exc).__name__}: {exc}"}

        logger.debug("Recorded signal: %s for %r (resolved=%s, sentiment=%s)", intent, entity, resolved, sentiment)
        return {"success": True, "message": "Signal recorded", "signal_count": len(signals)}
