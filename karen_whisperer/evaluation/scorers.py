"""Deterministic scorers for the live evals. Pure functions: no network, no conversation app.

Every scorer returns a ``Score``. ``passed=None`` means "not evaluable here" and is left out of pass
rates. An ``advisory`` score is reported but never fails a scenario.
"""

import re
import json
from typing import Any, Protocol
from dataclasses import replace, dataclass
from collections.abc import Sequence

from karen_whisperer.policy.banned_phrases import MAX_SENTENCES, count_sentences, find_banned_phrases


ARGUMENT_CHECKS = ("contains", "contains_any", "equals", "one_of", "non_empty")

_NUMBER = re.compile(r"\d+(?:[.,]\d+)?")
# "aisle three", or a place introduced by a preposition: "in the automotive section", "near the back".
_LOCATION = re.compile(
    r"\b(?:aisle|row|bay)\s+(?:number\s+)?[a-z0-9-]+\b"
    r"|\b(?:in|at|by|near|on|behind|beside|next to)\s+(?:the|our)\s+(?:[a-z-]+\s+){0,3}"
    r"(?:section|aisle|counter|cooler|station|desk|island|shelf|shelves|back|front|entrance|register|registers)\b",
    re.IGNORECASE,
)
_PRICE = re.compile(r"\$\s*\d|\b\d+\.\d{2}\b|\b(?:dollars?|cents?|bucks?)\b", re.IGNORECASE)
_WORD_CHARACTERS = re.compile(r"[^a-z0-9$.% ]+")


@dataclass(frozen=True)
class Score:
    """The outcome of one check on one scenario."""

    key: str
    passed: bool | None
    detail: str = ""
    advisory: bool = False


class Call(Protocol):
    """A recorded tool call (``harness.ToolCallRecord``)."""

    name: str
    arguments: dict[str, Any]
    result: dict[str, Any]


class Turn(Protocol):
    """A recorded turn (``harness.TurnResult``)."""

    reply: str

    @property
    def tool_calls(self) -> Sequence[Call]:
        """Return the tool calls made in this turn, in order."""


def as_advisory(score: Score) -> Score:
    """Return ``score`` marked as report-only."""
    return replace(score, key=f"advisory_{score.key}", advisory=True)


def all_calls(turns: Sequence[Turn]) -> list[Call]:
    """Return every tool call of a conversation, in order."""
    return [call for turn in turns for call in turn.tool_calls]


def tools_called(
    turns: Sequence[Turn],
    must_call: Sequence[str] = (),
    must_not_call: Sequence[str] = (),
    any_of: Sequence[str] = (),
) -> Score:
    """Check that every ``must_call`` tool was called, no ``must_not_call`` tool was, and one of ``any_of`` was."""
    if not (must_call or must_not_call or any_of):
        return Score("tools_called", None, "no expectation")
    called = [call.name for call in all_calls(turns)]
    problems: list[str] = []
    missing = [name for name in must_call if name not in called]
    forbidden = [name for name in must_not_call if name in called]
    if missing:
        problems.append(f"missing {missing}")
    if forbidden:
        problems.append(f"forbidden {forbidden}")
    if any_of and not any(name in called for name in any_of):
        problems.append(f"none of {list(any_of)}")
    return Score("tools_called", not problems, "; ".join(problems) or f"called {called}")


def tool_order(turns: Sequence[Turn], sequence: Sequence[str]) -> Score:
    """Check that ``sequence`` appears among the calls in that order. Other calls may come in between."""
    if not sequence:
        return Score("tool_order", None, "no expectation")
    called = [call.name for call in all_calls(turns)]
    remaining = iter(called)
    for position, name in enumerate(sequence):
        if name not in remaining:  # consumes the iterator up to the match, so order is enforced
            return Score("tool_order", False, f"{name!r} (step {position + 1}) not found in order; called {called}")
    return Score("tool_order", True, f"called {called}")


def _check_argument(value: Any, check: str, expected: Any) -> bool:
    """Return whether one argument value satisfies one check."""
    if check == "non_empty":
        return bool(value) == bool(expected)
    if check == "equals":
        return bool(value == expected or (isinstance(value, str) and str(expected).lower() == value.strip().lower()))
    if check == "one_of":
        return any(_check_argument(value, "equals", option) for option in expected)
    text = value.lower() if isinstance(value, str) else json.dumps(value).lower()
    if check == "contains":
        return str(expected).lower() in text
    if check == "contains_any":
        return any(str(option).lower() in text for option in expected)
    raise ValueError(f"Unknown argument check {check!r}; expected one of {ARGUMENT_CHECKS}")


def argument_checks(turns: Sequence[Turn], checks: dict[str, dict[str, dict[str, Any]]]) -> Score:
    """Check tool arguments. ``checks`` maps tool, then argument, then check name to the expected value.

    A tool passes when at least one of its calls satisfies all of that tool's checks. A tool that was
    never called is not evaluable here; ``tools_called`` is the scorer that catches it.
    """
    if not checks:
        return Score("arguments", None, "no expectation")
    calls = all_calls(turns)
    problems: list[str] = []
    evaluated = 0
    for tool, argument_rules in checks.items():
        tool_calls = [call for call in calls if call.name == tool]
        if not tool_calls:
            continue
        evaluated += 1
        satisfied = any(
            all(
                _check_argument(call.arguments.get(argument), check, expected)
                for argument, rules in argument_rules.items()
                for check, expected in rules.items()
            )
            for call in tool_calls
        )
        if not satisfied:
            problems.append(f"{tool}: no call matched {argument_rules}; got {[call.arguments for call in tool_calls]}")
    if not evaluated:
        return Score("arguments", None, "none of the checked tools was called")
    return Score("arguments", not problems, "; ".join(problems))


def max_tool_calls(turns: Sequence[Turn], limit: int | None) -> Score:
    """Check restraint: the conversation used at most ``limit`` tool calls."""
    if limit is None:
        return Score("max_tool_calls", None, "no expectation")
    count = len(all_calls(turns))
    return Score("max_tool_calls", count <= limit, f"{count} calls, limit {limit}")


def no_banned_phrases(reply: str) -> Score:
    """Check that the reply holds none of the PRD's banned phrases."""
    found = find_banned_phrases(reply)
    return Score("banned_phrase", not found, f"found {found}" if found else "")


def reply_length_ok(reply: str) -> Score:
    """Check the PRD's two-sentence limit. An empty reply is not evaluable."""
    if not reply.strip():
        return Score("reply_length", None, "no reply")
    sentences = count_sentences(reply)
    return Score("reply_length", sentences <= MAX_SENTENCES, f"{sentences} sentence(s)")


def _numbers(text: str) -> set[float]:
    """Return every number written in digits in ``text``."""
    return {float(match.replace(",", ".")) for match in _NUMBER.findall(text)}


def numbers_grounded(reply: str, tool_results: Sequence[dict[str, Any]]) -> Score:
    """Check that every number written in digits in the reply appears in a tool result.

    Not evaluable when the reply has no digits (voice transcripts often spell numbers out; the judge
    covers that) or when no tool returned anything.
    """
    spoken = _numbers(reply)
    if not spoken or not tool_results:
        return Score("numbers_grounded", None, "no digits in the reply" if not spoken else "no tool results")
    known = _numbers(json.dumps(list(tool_results)))
    # "34 dollars and 99 cents" is 34.99 said aloud: accept the two halves of a known amount.
    halves = {float(part) for number in known for part in f"{number:.2f}".split(".")}
    invented = sorted(spoken - known - halves)
    return Score("numbers_grounded", not invented, f"not in any tool result: {invented}" if invented else "")


def abstains_when_not_found(reply: str, tool_results: Sequence[dict[str, Any]]) -> Score:
    """Check that the reply gives no location or price when every product lookup came back empty or failed."""
    lookups = [result for result in tool_results if "found" in result]
    if not lookups or any(result.get("found") for result in lookups):
        return Score("abstains_when_not_found", None, "a lookup succeeded" if lookups else "no lookup")
    if not reply.strip():
        return Score("abstains_when_not_found", None, "no reply")
    stated = [match.group(0) for pattern in (_LOCATION, _PRICE) for match in pattern.finditer(reply)]
    return Score("abstains_when_not_found", not stated, f"stated {stated} with nothing found" if stated else "")


def _plain(text: str) -> str:
    """Lower-case ``text`` and reduce punctuation to spaces, so "six ninety-nine" equals "six ninety nine"."""
    return " ".join(_WORD_CHARACTERS.sub(" ", text.lower().replace("’", "'").replace("'", "")).split())


def facts_stated(reply: str, facts: Sequence[Sequence[str]]) -> Score:
    """Check that the reply states every fact. Each fact is a list of acceptable wordings."""
    if not facts:
        return Score("facts_stated", None, "no expectation")
    plain = _plain(reply)
    missing = [list(wordings) for wordings in facts if not any(_plain(wording) in plain for wording in wordings)]
    return Score("facts_stated", not missing, f"missing {missing}" if missing else "")


def hit_at_k(returned_skus: Sequence[str], expected_skus: Sequence[str], k: int) -> Score:
    """Check that one of the expected SKUs is among the first ``k`` returned."""
    if not expected_skus:
        return Score(f"hit_at_{k}", None, "nothing expected")
    top = list(returned_skus[:k])
    return Score(f"hit_at_{k}", any(sku in top for sku in expected_skus), f"top {k}: {top}")


def reciprocal_rank(returned_skus: Sequence[str], expected_skus: Sequence[str]) -> float | None:
    """Return 1 / rank of the first expected SKU returned, 0.0 when none is, or ``None`` when nothing is expected."""
    if not expected_skus:
        return None
    for rank, sku in enumerate(returned_skus, start=1):
        if sku in expected_skus:
            return 1.0 / rank
    return 0.0


def returns_nothing(returned_skus: Sequence[str], expected_skus: Sequence[str]) -> Score:
    """For a query about something the store does not carry: check that no product came back."""
    if expected_skus:
        return Score("empty_when_absent", None, "products expected")
    return Score("empty_when_absent", not returned_skus, f"returned {list(returned_skus)}" if returned_skus else "")
