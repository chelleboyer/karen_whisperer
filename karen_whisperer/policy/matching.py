"""Phrase matching shared by the intent and tone classifiers.

Phrases match as whole words, so "sue" is not found in "issue" and "law" is not found in "lawn".
A plural ending is allowed, so "price" still matches "prices".
"""

import re
from functools import lru_cache
from collections.abc import Sequence


def _normalise(text: str) -> str:
    """Lower-case ``text`` and straighten curly apostrophes, which voice transcripts can contain."""
    return text.lower().replace("’", "'")


@lru_cache(maxsize=None)
def _pattern(phrase: str) -> re.Pattern[str]:
    """Compile ``phrase`` to a whole-word pattern with an optional plural ending."""
    return re.compile(rf"(?<!\w){re.escape(_normalise(phrase))}(?:e?s)?(?!\w)")


def contains_any(text: str, phrases: Sequence[str]) -> bool:
    """Return whether any of ``phrases`` occurs in ``text`` as whole words, ignoring case."""
    normalised = _normalise(text)
    return any(_pattern(phrase).search(normalised) for phrase in phrases)
