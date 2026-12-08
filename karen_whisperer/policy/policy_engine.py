from __future__ import annotations

"""Policy engine for Karen Whisperer retail assistant.

Implements PRD section 5.3 and 9 policy logic. The engine maps (intent, tone)
to a high-level policy decision and escalation flag. It is intentionally
transparent and rule-based so behavior is easy to audit.
"""

from dataclasses import dataclass
from typing import Literal, Optional

from .intent_classifier import Intent
from .tone_classifier import Tone


PolicyName = Literal[
    "reassure",
    "clarify",
    "route_to_staff",
    "escalate_to_manager",
    "decline_and_escalate",
    "reassure_and_escalate",
]


@dataclass
class PolicyDecision:
    policy: PolicyName
    escalate: bool
    escalate_target: Optional[str] = None  # e.g. "staff", "manager"
    reason: Optional[str] = None


def decide_policy(
    intent: Intent,
    tone: Tone,
    *,
    intent_confidence: float | None = None,
    tone_confidence: float | None = None,
    compliance_sensitive: bool | None = None,
) -> PolicyDecision:
    """Decide policy and escalation based on intent and tone.

    Key PRD-aligned behaviors:
    - Manager requests always escalate to manager.
    - Hostile tone generally escalates.
    - Compliance-sensitive interactions bias toward escalation.
    - Low-confidence classifications bias toward escalation.
    """
    # Mandatory escalation triggers first
    if intent == "manager_request":
        return PolicyDecision(
            policy="escalate_to_manager",
            escalate=True,
            escalate_target="manager",
            reason="Customer explicitly requested a manager.",
        )

    if compliance_sensitive:
        return PolicyDecision(
            policy="decline_and_escalate",
            escalate=True,
            escalate_target="manager",
            reason="Compliance-sensitive scenario detected.",
        )

    if tone == "hostile":
        return PolicyDecision(
            policy="reassure_and_escalate",
            escalate=True,
            escalate_target="manager",
            reason="Hostile interaction tone detected.",
        )

    # Confidence-based escalation
    low_intent_conf = intent_confidence is not None and intent_confidence < 0.6
    low_tone_conf = tone_confidence is not None and tone_confidence < 0.6
    if low_intent_conf or low_tone_conf:
        return PolicyDecision(
            policy="route_to_staff",
            escalate=True,
            escalate_target="staff",
            reason="Low classifier confidence; safer to route to staff.",
        )

    # Intent and tone-specific rules
    if intent == "pricing_issue":
        if tone in ("frustrated", "angry"):
            return PolicyDecision(
                policy="reassure_and_escalate",
                escalate=True,
                escalate_target="staff",
                reason="Pricing issue with negative tone.",
            )
        return PolicyDecision(
            policy="clarify",
            escalate=False,
            reason="Pricing question with non-hostile tone.",
        )

    if intent == "wait_time_complaint":
        if tone in ("frustrated", "angry"):
            return PolicyDecision(
                policy="reassure",
                escalate=False,
                reason="Apologize and set expectations about wait time.",
            )
        return PolicyDecision(
            policy="clarify",
            escalate=False,
            reason="Clarify wait expectations.",
        )

    if intent == "product_question":
        return PolicyDecision(
            policy="clarify",
            escalate=False,
            reason="Help locate or suggest products.",
        )

    if intent == "hostile_interaction":
        return PolicyDecision(
            policy="reassure_and_escalate",
            escalate=True,
            escalate_target="manager",
            reason="Hostile language about store or staff.",
        )

    if intent == "compliance_sensitive":
        return PolicyDecision(
            policy="decline_and_escalate",
            escalate=True,
            escalate_target="manager",
            reason="Compliance-sensitive request.",
        )

    # Default: general help
    if tone in ("frustrated", "angry"):
        return PolicyDecision(
            policy="reassure",
            escalate=False,
            reason="Customer upset but no specific escalation trigger.",
        )

    if tone == "confused":
        return PolicyDecision(
            policy="clarify",
            escalate=False,
            reason="Customer appears confused; clarify information.",
        )

    return PolicyDecision(
        policy="clarify",
        escalate=False,
        reason="General help interaction.",
    )


__all__ = ["PolicyName", "PolicyDecision", "decide_policy"]

