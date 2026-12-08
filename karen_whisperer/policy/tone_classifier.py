"""Rule-based tone classifier: deterministic and cheap, so it runs on every turn and in offline evals.

Tone is read from wording only. Speech-to-text output rarely carries "!" or "?", so punctuation is ignored.
"""

from typing import Literal
from dataclasses import dataclass

from karen_whisperer.policy.matching import contains_any


Tone = Literal["neutral", "confused", "frustrated", "angry", "hostile"]

HOSTILE_KEYWORDS = [
    "you people",
    "get you fired",
    "report you",
    "sue",
    "suing",
    "lawyer",
    "harass",
    "harassed",
    "harassing",
    "harassment",
]
ANGRY_KEYWORDS = ["mad", "angry", "pissed", "unacceptable", "hate"]
CONFUSED_KEYWORDS = [
    "i don't understand",
    "not sure",
    "confused",
    "confusing",
    "what do you mean",
    "explain again",
    "can you explain",
    "first time",
    "where do i start",
    "where to start",
    "why do i have to",
    "how does this work",
]
FRUSTRATED_KEYWORDS = [
    "ridiculous",
    "terrible",
    "awful",
    "tired of this",
    "again",
    "every time",
    "keep happening",
    "why does this always",
    "so slow",
    "taking so long",
]


@dataclass
class ToneResult:
    """The tone of one utterance and how sure the classifier is (0 to 1)."""

    tone: Tone
    confidence: float


def classify_tone(transcript: str) -> ToneResult:
    """Classify the emotional tone of a customer utterance."""
    text = transcript.strip().lower()
    if not text:
        return ToneResult(tone="neutral", confidence=0.4)

    if contains_any(text, HOSTILE_KEYWORDS):
        return ToneResult(tone="hostile", confidence=0.95)
    if contains_any(text, ANGRY_KEYWORDS):
        return ToneResult(tone="angry", confidence=0.9)
    if contains_any(text, FRUSTRATED_KEYWORDS):
        return ToneResult(tone="frustrated", confidence=0.8)
    if contains_any(text, CONFUSED_KEYWORDS):
        return ToneResult(tone="confused", confidence=0.75)
    return ToneResult(tone="neutral", confidence=0.7)


__all__ = ["Tone", "ToneResult", "classify_tone"]
