from __future__ import annotations

"""Rule-based tone classifier for Karen Whisperer retail assistant.

Implements the tone classification requirement from the PRD using a
lightweight heuristic detector so it can run cheaply and deterministically.
"""

from dataclasses import dataclass
from typing import Literal


Tone = Literal["neutral", "confused", "frustrated", "angry", "hostile"]


@dataclass
class ToneResult:
    tone: Tone
    confidence: float


NEGATIVE_KEYWORDS = [
    "mad",
    "angry",
    "pissed",
    "ridiculous",
    "unacceptable",
    "terrible",
    "awful",
    "hate",
]

HOSTILE_KEYWORDS = [
    "you people",
    "get you fired",
    "report you",
    "sue",
    "lawyer",
    "harass",
]

CONFUSED_KEYWORDS = [
    "i don't understand",
    "not sure",
    "confused",
    "what do you mean",
    "explain again",
    "can you explain",
]

FRUSTRATED_KEYWORDS = [
    "tired of this",
    "again",
    "every time",
    "keep happening",
    "why does this always",
    "so slow",
    "taking so long",
]


def _contains_any(text: str, keywords: list[str]) -> bool:
    lowered = text.lower()
    return any(k in lowered for k in keywords)


def classify_tone(transcript: str) -> ToneResult:
    """Classify emotional tone from transcript text."""
    text = transcript.strip().lower()
    if not text:
        return ToneResult(tone="neutral", confidence=0.4)

    if _contains_any(text, HOSTILE_KEYWORDS):
        return ToneResult(tone="hostile", confidence=0.95)

    if _contains_any(text, NEGATIVE_KEYWORDS):
        # differentiate between angry vs frustrated below
        if "!" in text or "!!" in text:
            return ToneResult(tone="angry", confidence=0.9)
        return ToneResult(tone="frustrated", confidence=0.8)

    if _contains_any(text, FRUSTRATED_KEYWORDS):
        return ToneResult(tone="frustrated", confidence=0.8)

    if _contains_any(text, CONFUSED_KEYWORDS) or text.endswith("?"):
        return ToneResult(tone="confused", confidence=0.75)

    return ToneResult(tone="neutral", confidence=0.7)


__all__ = ["Tone", "ToneResult", "classify_tone"]

