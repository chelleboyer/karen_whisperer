"""Reply style rules from PRD section 9: phrases the robot must never say, and the two-sentence limit."""

import re


BANNED_PHRASES = [
    "calm down",
    "that's not my fault",
    "you need to",
    "company policy says",
]
MAX_SENTENCES = 2

# Sentence-ending punctuation followed by a space or the end of the text, so "6.99" is not two sentences.
_SENTENCE_END = re.compile(r"[.!?]+(?=\s|$)")


def find_banned_phrases(text: str) -> list[str]:
    """Return the banned phrases present in ``text``, in the order of ``BANNED_PHRASES``."""
    lowered = text.lower().replace("’", "'")  # voice transcripts can use the curly apostrophe
    return [phrase for phrase in BANNED_PHRASES if phrase in lowered]


def count_sentences(text: str) -> int:
    """Return how many sentences ``text`` holds. Text without closing punctuation counts as one."""
    stripped = text.strip()
    count = len(_SENTENCE_END.findall(stripped))
    if stripped and stripped[-1] not in ".!?":
        count += 1
    return max(1, count)
