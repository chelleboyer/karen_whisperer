"""Rule-based policy engine (PRD sections 5.3 and 9): maps intent and tone to a policy and an escalation flag.

The rules are deliberately transparent so behaviour is easy to audit. The order of the checks in
``decide_policy`` is part of the behaviour.
"""

from typing import Literal
from dataclasses import dataclass

from karen_whisperer.policy.tone_classifier import Tone
from karen_whisperer.policy.intent_classifier import Intent


PolicyName = Literal[
    "reassure",
    "clarify",
    "route_to_staff",
    "escalate_to_manager",
    "decline_and_escalate",
    "reassure_and_escalate",
]

LOW_CONFIDENCE = 0.6
NEGATIVE_TONES = ("frustrated", "angry")


@dataclass
class PolicyDecision:
    """The policy for one utterance, whether to escalate, to whom ("staff" or "manager"), and why."""

    policy: PolicyName
    escalate: bool
    escalate_target: str | None = None
    reason: str | None = None


def decide_policy(
    intent: Intent,
    tone: Tone,
    *,
    intent_confidence: float | None = None,
    tone_confidence: float | None = None,
) -> PolicyDecision:
    """Decide policy and escalation from intent and tone.

    Mandatory escalations come first (manager request, compliance-sensitive request, hostile tone),
    then low classifier confidence, then the rules for each intent.
    """
    if intent == "manager_request":
        return PolicyDecision(
            policy="escalate_to_manager",
            escalate=True,
            escalate_target="manager",
            reason="Customer explicitly requested a manager.",
        )

    if intent == "compliance_sensitive":
        return PolicyDecision(
            policy="decline_and_escalate",
            escalate=True,
            escalate_target="manager",
            reason="Compliance-sensitive request.",
        )

    if tone == "hostile":
        return PolicyDecision(
            policy="reassure_and_escalate",
            escalate=True,
            escalate_target="manager",
            reason="Hostile interaction tone detected.",
        )

    low_intent_confidence = intent_confidence is not None and intent_confidence < LOW_CONFIDENCE
    low_tone_confidence = tone_confidence is not None and tone_confidence < LOW_CONFIDENCE
    if low_intent_confidence or low_tone_confidence:
        return PolicyDecision(
            policy="route_to_staff",
            escalate=True,
            escalate_target="staff",
            reason="Low classifier confidence; safer to route to staff.",
        )

    if intent == "pricing_issue":
        if tone in NEGATIVE_TONES:
            return PolicyDecision(
                policy="reassure_and_escalate",
                escalate=True,
                escalate_target="staff",
                reason="Pricing issue with negative tone.",
            )
        return PolicyDecision(policy="clarify", escalate=False, reason="Pricing question with non-hostile tone.")

    if intent == "wait_time_complaint":
        if tone in NEGATIVE_TONES:
            return PolicyDecision(
                policy="reassure", escalate=False, reason="Apologize and set expectations about wait time."
            )
        return PolicyDecision(policy="clarify", escalate=False, reason="Clarify wait expectations.")

    if intent == "product_question":
        return PolicyDecision(policy="clarify", escalate=False, reason="Help locate or suggest products.")

    if intent == "hostile_interaction":
        return PolicyDecision(
            policy="reassure_and_escalate",
            escalate=True,
            escalate_target="manager",
            reason="Hostile language about store or staff.",
        )

    if tone in NEGATIVE_TONES:
        return PolicyDecision(
            policy="reassure", escalate=False, reason="Customer upset but no specific escalation trigger."
        )
    return PolicyDecision(policy="clarify", escalate=False, reason="General help interaction.")


__all__ = ["PolicyName", "PolicyDecision", "decide_policy"]
