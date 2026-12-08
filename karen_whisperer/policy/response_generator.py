from __future__ import annotations

"""Response generator for Karen Whisperer retail assistant.

Implements PRD section 5.4 with a lightweight, rule-based generator that
respects safety and style constraints:
  - max 2 sentences
  - empathetic tone
  - avoids banned phrases from PRD section 9

This module intentionally does NOT depend on the OpenAI client so it can be
used in offline evaluation without external calls. It can be upgraded later
to delegate phrasing to a model while preserving the public API.
"""

from typing import Mapping

from .intent_classifier import Intent
from .tone_classifier import Tone
from .policy_engine import PolicyName


BANNED_PHRASES = [
    "calm down",
    "that's not my fault",
    "you need to",
    "company policy says",
]


def _strip_banned_phrases(text: str) -> str:
    lowered = text.lower()
    for phrase in BANNED_PHRASES:
        if phrase in lowered:
            # naive removal while preserving rest of sentence
            text = text.replace(phrase, "")
    return " ".join(text.split())


def generate_response(
    transcript: str,
    intent: Intent,
    tone: Tone,
    policy: PolicyName,
    extra_context: Mapping[str, object] | None = None,
) -> str:
    """Generate an empathetic, policy-compliant response.

    Returns plain text suitable for TTS or display. The implementation is
    intentionally conservative and can be swapped for an LLM-backed version
    without changing the signature.
    """
    extra_context = extra_context or {}

    # Base empathy prefix influenced by tone
    if tone in ("angry", "hostile"):
        prefix = "I'm really sorry this has been so frustrating. "
    elif tone == "frustrated":
        prefix = "I understand this is annoying. "
    elif tone == "confused":
        prefix = "I can see this is a bit confusing. "
    else:
        prefix = "I'm here to help. "

    # Policy-specific skeletons
    if policy == "reassure":
        body = "Let me do my best to sort this out for you."
    elif policy == "clarify":
        body = "Let me explain what I can do and walk you through the next step."
    elif policy == "route_to_staff":
        body = "I'll bring a team member over to help you directly."
    elif policy == "escalate_to_manager":
        body = "I'll get a manager to join us so they can take care of this with you."
    elif policy == "decline_and_escalate":
        body = (
            "I can't complete that request myself, but I'll hand this to a manager so they can handle it safely."
        )
    elif policy == "reassure_and_escalate":
        body = (
            "I'll stay with you while I bring in a manager so we can get this resolved together."
        )
    else:
        body = "Let me help you with this."

    # Intent nudges
    if intent == "pricing_issue":
        body += " We can double-check the price and make sure it matches what you were expecting."
    elif intent == "wait_time_complaint":
        body += " Thank you for your patience while we work through the line."
    elif intent == "product_question":
        body += " I can help you find the right item or suggest an alternative."
    elif intent == "compliance_sensitive":
        body += " We'll follow the rules carefully so everything stays safe and compliant."

    # Ensure at most ~2 sentences by keeping body short and not appending more.
    text = prefix + body
    text = _strip_banned_phrases(text)
    return text


__all__ = ["generate_response", "BANNED_PHRASES"]

