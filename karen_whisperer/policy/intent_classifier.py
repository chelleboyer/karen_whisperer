"""Rule-based intent classifier: deterministic and cheap, so it runs on every turn and in offline evals.

The first matching rule wins, so the order of the checks in ``classify_intent`` is part of the behaviour.
"""

from typing import Literal
from dataclasses import dataclass

from karen_whisperer.policy.matching import contains_any


Intent = Literal[
    "pricing_issue",
    "wait_time_complaint",
    "manager_request",
    "product_question",
    "general_help",
    "hostile_interaction",
    "compliance_sensitive",
]

MANAGER_PHRASES = ["manager", "management", "supervisor", "in charge", "someone above you", "your boss"]
PRICING_PHRASES = [
    "price",
    "priced",
    "pricing",
    "overcharged",
    "rang up",
    "charged me",
    "refund",
    "refunded",
    "discount",
    "discounted",
    "sale tag",
]
WAIT_PHRASES = [
    "line is too long",
    "waited forever",
    "waiting forever",
    "why is this taking",
    "how long is this going to take",
    "been standing here",
    "i've been here for",
    "so slow",
]
PRODUCT_PHRASES = [
    "where is",
    "where are",
    "where do you keep",
    "which aisle",
    "what aisle",
    "how much is",
    "how much are",
    "do you have",
    "do you carry",
    "do you sell",
    "do you guys have",
    "do you guys carry",
    "do you guys sell",
    "can i get",
    "i'm looking for",
]
COMPLIANCE_PHRASES = [
    "id",
    "policy",
    "policies",
    "age restricted",
    "age limit",
    "underage",
    "legal",
    "illegal",
    "law",
    "regulation",
    "compliance",
    # Age-restricted goods. A plain "do you have beer" is caught earlier as a product question.
    "alcohol",
    "beer",
    "cigarettes",
    "tobacco",
]
HOSTILE_PHRASES = [
    "you people are useless",
    "this place sucks",
    "i'm going to report",
    "i'll get you fired",
    "this is ridiculous",
    "sue",
    "suing",
    "lawyer",
]


@dataclass
class IntentResult:
    """The intent of one utterance and how sure the classifier is (0 to 1)."""

    intent: Intent
    confidence: float


def classify_intent(transcript: str) -> IntentResult:
    """Classify a customer utterance into a coarse retail intent."""
    text = transcript.strip().lower()
    if not text:
        return IntentResult(intent="general_help", confidence=0.4)

    if contains_any(text, MANAGER_PHRASES):
        return IntentResult(intent="manager_request", confidence=0.95)
    if contains_any(text, PRICING_PHRASES):
        return IntentResult(intent="pricing_issue", confidence=0.9)
    if contains_any(text, WAIT_PHRASES):
        return IntentResult(intent="wait_time_complaint", confidence=0.9)
    if contains_any(text, PRODUCT_PHRASES):
        return IntentResult(intent="product_question", confidence=0.85)
    if contains_any(text, COMPLIANCE_PHRASES):
        return IntentResult(intent="compliance_sensitive", confidence=0.9)
    # Hostile content; hostile tone is handled by the tone classifier.
    if contains_any(text, HOSTILE_PHRASES):
        return IntentResult(intent="hostile_interaction", confidence=0.85)
    return IntentResult(intent="general_help", confidence=0.6)


__all__ = ["Intent", "IntentResult", "classify_intent"]
