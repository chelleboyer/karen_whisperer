"""Signal tracking tool - records interaction signals for pattern detection.

This tool allows Reachy to record summarized interaction signals that can be
aggregated over time to detect patterns worth escalating.
"""

import logging
from typing import Any, Dict
from datetime import datetime

from karen_whisperer.signals import load_signals, save_signals

# Import Tool base class from conversation app
from reachy_mini_conversation_app.tools.core_tools import Tool, ToolDependencies

logger = logging.getLogger(__name__)


class RecordInteractionSignalTool(Tool):
    """Record a summarized interaction signal.
    
    Each meaningful interaction produces a compact, structured summary that
    can be analyzed for patterns. This is NOT logging - it's signal extraction.
    
    Design principle: Judgment over Logging
    - Store structured signals, not raw transcripts
    - Focus on meaningful patterns, not every word
    """
    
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
                "description": "High-level user intent (e.g., product_search, directions, complaint, question)"
            },
            "entity": {
                "type": "string",
                "description": "Primary subject of interaction (e.g., specific product, location, topic)"
            },
            "resolved": {
                "type": "boolean",
                "description": "Whether you fully resolved the user's request"
            },
            "confidence": {
                "type": "number",
                "minimum": 0.0,
                "maximum": 1.0,
                "description": "Your confidence in the response quality (0.0 to 1.0)"
            },
            "sentiment": {
                "type": "string",
                "enum": ["positive", "neutral", "frustrated", "angry"],
                "description": "User's sentiment during interaction"
            }
        },
        "required": ["intent", "entity", "resolved", "confidence", "sentiment"]
    }
    
    async def __call__(
        self,
        deps: ToolDependencies,
        intent: str,
        entity: str,
        resolved: bool,
        confidence: float,
        sentiment: str,
        **kwargs: Any
    ) -> Dict[str, Any]:
        """Record an interaction signal.
        
        Args:
            deps: Tool dependencies
            intent: User's intent
            entity: Main subject
            resolved: Whether request was fulfilled
            confidence: Confidence score 0-1
            sentiment: User sentiment
            
        Returns:
            Confirmation of recording
        """
        signal = {
            "timestamp": datetime.utcnow().isoformat(),
            "intent": intent,
            "entity": entity,
            "resolved": resolved,
            "confidence": confidence,
            "sentiment": sentiment
        }
        
        # Load existing signals, append new one, save back
        signals = load_signals()
        signals.append(signal)
        save_signals(signals)
        
        logger.debug(
            f"Recorded signal: {intent} for '{entity}' "
            f"(resolved={resolved}, confidence={confidence:.2f}, sentiment={sentiment})"
        )
        
        return {
            "success": True,
            "message": "Signal recorded",
            "signal_count": len(signals)
        }
