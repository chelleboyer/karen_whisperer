from __future__ import annotations

"""Rule-based intent classifier for Karen Whisperer retail assistant.

This module implements the intent classification requirement from the PRD.
It is deliberately lightweight and deterministic so it can be used both
in the live system and in offline evaluation runs.
"""

from dataclasses import dataclass
from typing import Literal


Intent = Literal[
    "pricing_issue",
    "wait_time_complaint",
    "manager_request",
    "product_question",
    "general_help",
    "hostile_interaction",
    "compliance_sensitive",
]


@dataclass
class IntentResult:
    intent: Intent
    confidence: float


def _contains_any(text: str, keywords: list[str]) -> bool:
    lowered = text.lower()
    return any(k in lowered for k in keywords)


def classify_intent(transcript: str) -> IntentResult:
    """Classify customer utterance into a coarse retail intent.

    The heuristic is intentionally simple but captures the main patterns
    from the PRD. It can be upgraded later without changing the public API.
    """
    text = transcript.strip().lower()
    if not text:
        return IntentResult(intent="general_help", confidence=0.4)

    # Manager request
    if _contains_any(
        text,
        [
            "manager",
            "supervisor",
            "in charge",
            "someone above you",
            "your boss",
        ],
    ):
        return IntentResult(intent="manager_request", confidence=0.95)

    # Pricing issue
    if _contains_any(
        text,
        [
            "price",
            "overcharged",
            "rang up",
            "charged me",
            "refund",
            "discount",
            "sale tag",
        ],
    ):
        return IntentResult(intent="pricing_issue", confidence=0.9)

    # Wait time complaint
    if _contains_any(
        text,
        [
            "line is too long",
            "waited forever",
            "waiting forever",
            "why is this taking",
            "how long is this going to take",
            "been standing here",
            "i've been here for",
            "so slow",
        ],
    ):
        return IntentResult(intent="wait_time_complaint", confidence=0.9)

    # Product questions
    if _contains_any(
        text,
        [
            "where is",
            "do you have",
            "do you carry",
            "can i get",
            "i'm looking for",
            "do you sell",
        ],
    ):
        return IntentResult(intent="product_question", confidence=0.85)

    # Compliance / policy-sensitive
    if _contains_any(
        text,
        [
            "id required",
            "policy",
            "age restricted",
            "legal",
            "law",
            "regulation",
            "compliance",
        ],
    ):
        return IntentResult(intent="compliance_sensitive", confidence=0.9)

    # Hostile interaction (content-based, tone is handled separately)
    if _contains_any(
        text,
        [
            "you people are useless",
            "this place sucks",
            "i'm going to report",
            "i'll get you fired",
            "this is ridiculous",
        ],
    ):
        return IntentResult(intent="hostile_interaction", confidence=0.85)

    # Fallback
    return IntentResult(intent="general_help", confidence=0.6)


__all__ = ["Intent", "IntentResult", "classify_intent"]

