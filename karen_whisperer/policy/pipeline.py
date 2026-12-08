"""The policy pipeline in one call: classify intent and tone, then decide the policy.

Used for analytics only (turn tracing and evals). It does not steer the live conversation.
"""

from dataclasses import dataclass

from karen_whisperer.policy.policy_engine import PolicyDecision, decide_policy
from karen_whisperer.policy.tone_classifier import ToneResult, classify_tone
from karen_whisperer.policy.intent_classifier import IntentResult, classify_intent


@dataclass(frozen=True)
class PolicyOutcome:
    """What the pipeline concluded about one customer utterance."""

    intent: IntentResult
    tone: ToneResult
    decision: PolicyDecision


def evaluate_transcript(transcript: str) -> PolicyOutcome:
    """Classify one customer utterance and decide the policy for it."""
    intent = classify_intent(transcript)
    tone = classify_tone(transcript)
    decision = decide_policy(
        intent=intent.intent,
        tone=tone.tone,
        intent_confidence=intent.confidence,
        tone_confidence=tone.confidence,
    )
    return PolicyOutcome(intent=intent, tone=tone, decision=decision)
