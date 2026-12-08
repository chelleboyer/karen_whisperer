"""Signal aggregation tool: reports counts and ratios for one topic so the model can judge whether to escalate."""

import logging
from typing import Any
from datetime import datetime, timedelta

from reachy_mini_conversation_app.tools.core_tools import Tool, ToolDependencies

from karen_whisperer.signals import utc_now, load_signals, parse_timestamp


logger = logging.getLogger(__name__)

NEGATIVE_SENTIMENTS = ("frustrated", "angry")
RECENT_SIGNALS = 5


def _in_window(signal: Any, entity: str, cutoff: datetime) -> bool:
    """Return whether a stored row is a signal for ``entity`` recorded after ``cutoff``. Malformed rows are not."""
    try:
        return str(signal["entity"]).lower() == entity.lower() and parse_timestamp(signal["timestamp"]) >= cutoff
    except (KeyError, TypeError, ValueError):
        return False


def _confidence(signal: dict[str, Any]) -> float:
    """Return a signal's confidence, or 0.0 when the stored value is not a number."""
    try:
        return float(signal.get("confidence", 0.0))
    except (TypeError, ValueError):
        return 0.0


class CheckSignalAggregatesTool(Tool):
    """Report aggregated signals for one entity. It informs; the model decides whether to escalate."""

    name = "check_signal_aggregates"
    description = (
        "Check aggregated signals for a specific topic or entity over a time window. "
        "Use this when you suspect a pattern (e.g., multiple people asking about the same thing). "
        "Returns counts and statistics to help you decide if escalation is needed."
    )

    parameters_schema = {
        "type": "object",
        "properties": {
            "entity": {
                "type": "string",
                "description": "The entity/topic to check (e.g., product name, location, topic)",
            },
            "window_hours": {
                "type": "number",
                "description": "How many hours back to check (e.g., 24 for last day)",
                "default": 24,
            },
        },
        "required": ["entity"],
    }

    async def __call__(
        self, deps: ToolDependencies, entity: str, window_hours: float = 24.0, **kwargs: Any
    ) -> dict[str, Any]:
        """Return counts, ratios and the most recent signals for ``entity`` within the time window."""
        try:
            entity = str(entity)
            if not float(window_hours) > 0:
                return {"error": "window_hours must be greater than 0", "entity": entity}
            cutoff = utc_now() - timedelta(hours=float(window_hours))
            relevant = [signal for signal in load_signals() if _in_window(signal, entity, cutoff)]
        except Exception as exc:
            logger.error("Could not aggregate signals for %r: %s", entity, exc)
            return {"error": f"{type(exc).__name__}: {exc}", "entity": entity}

        if not relevant:
            return {
                "entity": entity,
                "window_hours": window_hours,
                "count": 0,
                "message": f"No signals found for '{entity}' in the last {window_hours} hours",
            }

        total = len(relevant)
        unresolved = sum(1 for signal in relevant if not signal.get("resolved"))
        negative = sum(1 for signal in relevant if signal.get("sentiment") in NEGATIVE_SENTIMENTS)
        logger.info(
            "Aggregate check for %r: %d signals, %d unresolved, %d negative", entity, total, unresolved, negative
        )
        return {
            "entity": entity,
            "window_hours": window_hours,
            "count": total,
            "unresolved_count": unresolved,
            "unresolved_ratio": unresolved / total,
            "negative_sentiment_count": negative,
            "negative_sentiment_ratio": negative / total,
            "average_confidence": round(sum(_confidence(signal) for signal in relevant) / total, 2),
            "recent_signals": [
                {
                    "intent": signal.get("intent"),
                    "resolved": signal.get("resolved"),
                    "sentiment": signal.get("sentiment"),
                    "confidence": signal.get("confidence"),
                }
                for signal in relevant[-RECENT_SIGNALS:]
            ],
        }
