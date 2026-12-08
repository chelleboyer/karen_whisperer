"""The eval dataset files load, validate, and reject the mistakes that would silently skew an eval."""

import json
from typing import Any
from pathlib import Path
from datetime import datetime, timezone, timedelta

import pytest
from reachy_mini_conversation_app.profile_store import read_profile

from karen_whisperer.signals import parse_timestamp
from karen_whisperer.evaluation import datasets
from karen_whisperer.evaluation.datasets import DatasetError


def write_cases(tmp_path: Path, *cases: dict[str, Any]) -> Path:
    path = tmp_path / "cases.json"
    path.write_text(json.dumps(list(cases)), encoding="utf-8")
    return path


def test_the_shipped_datasets_load_with_the_planned_coverage() -> None:
    scenarios = datasets.load_classifier_scenarios()
    tool_selection = datasets.load_tool_selection_cases()
    agentic = datasets.load_agentic_cases()
    groundedness = datasets.load_groundedness_cases()
    retrieval = datasets.load_retrieval_queries()

    assert len(scenarios) >= 40 and {scenario.split for scenario in scenarios} == {"dev", "holdout"}
    assert len(tool_selection) >= 30 and all(len(case.turns) == 1 for case in tool_selection)
    assert len(agentic) >= 12 and any(len(case.turns) >= 3 for case in agentic)
    assert len(groundedness) >= 15 and all(case.tools for case in groundedness)
    assert len(retrieval) >= 30 and sum(not query.expected_skus for query in retrieval) == 5


def test_every_live_case_has_something_that_can_fail_it() -> None:
    for case in datasets.load_tool_selection_cases() + datasets.load_agentic_cases():
        expect = case.expect
        assert expect.tool_names() or expect.max_tool_calls is not None or case.facts, case.id


def test_the_escalation_cases_cover_all_three_patterns_and_restraint() -> None:
    agentic = {case.id: case for case in datasets.load_agentic_cases()}
    escalating = [case for case in agentic.values() if "escalate_to_slack" in case.expect.must_call]
    restrained = [case for case in agentic.values() if "escalate_to_slack" in case.expect.must_not_call]

    assert len(escalating) == 3 and all(case.seed_signals for case in escalating)
    assert len(restrained) >= 6
    assert agentic["ag_lookup_then_promo"].advisory.must_call == ["get_active_promos"]


def test_profile_tools_are_read_without_the_conversation_app() -> None:
    assert datasets.profile_tools() == list(read_profile("retail_assistant").default_tools)


def test_user_is_shorthand_for_a_single_turn(tmp_path: Path) -> None:
    path = write_cases(
        tmp_path, {"id": "a", "user": "where is the coffee", "must_call": ["lookup_product"], "facts": ["aisle 2"]}
    )

    case = datasets.load_tool_selection_cases(path)[0]

    assert (case.turns, case.expect.must_call, case.facts) == (
        ["where is the coffee"],
        ["lookup_product"],
        [["aisle 2"]],
    )


@pytest.mark.parametrize(
    ("case", "message"),
    [
        ({"id": "a", "user": "hi", "must_call": ["lookup_products"]}, "not tools in the profile"),
        ({"id": "a", "user": "hi", "tools": {"find_item": {}}}, "not in the profile"),
        ({"id": "a", "user": "hi", "arguments": {"lookup_product": {"query": {"matches": "x"}}}}, "unknown checks"),
        ({"id": "a", "user": "hi", "must_cal": ["dance"]}, "unknown field"),
        ({"id": "a", "user": "hi", "advisory": {"must_call": ["teleport"]}}, "advisory"),
        ({"id": "a", "user": "hi", "advisory": {"facts": []}}, "unknown expectation"),
        ({"id": "a", "user": "hi", "live_tools": ["dance"]}, "only the retail tools"),
        ({"id": "a", "user": "hi", "seed_signals": {"count": 3}}, "seed_signals"),
        ({"id": "a", "turns": []}, "needs"),
        ({"user": "hi"}, "no id"),
    ],
)
def test_a_malformed_case_is_rejected_with_a_message_naming_the_problem(
    tmp_path: Path, case: dict[str, Any], message: str
) -> None:
    with pytest.raises(DatasetError, match=message):
        datasets.load_live_cases(write_cases(tmp_path, case))


def test_duplicate_ids_are_rejected(tmp_path: Path) -> None:
    path = write_cases(tmp_path, {"id": "same", "user": "hi"}, {"id": "same", "user": "hello"})

    with pytest.raises(DatasetError, match="duplicate ids"):
        datasets.load_live_cases(path)


def test_suite_specific_rules(tmp_path: Path) -> None:
    two_turns = write_cases(tmp_path, {"id": "a", "turns": ["hi", "bye"]})

    with pytest.raises(DatasetError, match="exactly one customer line"):
        datasets.load_tool_selection_cases(two_turns)
    with pytest.raises(DatasetError, match="scripted tool results"):
        datasets.load_groundedness_cases(two_turns)


def test_a_missing_or_broken_file_is_a_clear_error(tmp_path: Path) -> None:
    broken = tmp_path / "broken.json"
    broken.write_text("[{", encoding="utf-8")

    with pytest.raises(DatasetError, match="not found"):
        datasets.load_retrieval_queries(tmp_path / "missing.json")
    with pytest.raises(DatasetError, match="not valid JSON"):
        datasets.load_retrieval_queries(broken)
    with pytest.raises(DatasetError, match="unknown split"):
        datasets.load_classifier_scenarios(
            write_cases(tmp_path, {"scenario_id": "a", "transcript": "hi", "split": "test"})
        )


def test_thresholds_default_to_nothing_gated(tmp_path: Path) -> None:
    path = tmp_path / "thresholds.json"
    path.write_text(json.dumps({"agentic": {"scenario_pass_rate": 0.85, "x": None}}), encoding="utf-8")

    assert datasets.load_thresholds("agentic", path) == {"scenario_pass_rate": 0.85, "x": None}
    assert datasets.load_thresholds("retrieval", path) == {}
    assert datasets.load_thresholds("agentic", tmp_path / "missing.json") == {}


def test_seed_signals_are_dated_relative_to_now() -> None:
    now = datetime(2026, 12, 8, 12, 0, tzinfo=timezone.utc)
    seeds = [
        {"entity": "oat milk", "count": 26, "resolved": False, "hours_ago_max": 20},
        {
            "entity": "oat milk",
            "count": 3,
            "resolved": True,
            "sentiment": "angry",
            "hours_ago_max": 96,
            "hours_ago_min": 48,
        },
    ]

    signals = datasets.expand_seed_signals(seeds, now)
    ages = [now - parse_timestamp(signal["timestamp"]) for signal in signals]

    assert len(signals) == 29
    assert ages == sorted(ages, reverse=True)
    assert sum(age <= timedelta(hours=24) for age in ages) == 26
    assert min(ages) == timedelta(minutes=5) and max(ages) == timedelta(hours=96)
    assert {signal["sentiment"] for signal in signals[:3]} == {"angry"}
    assert set(signals[-1]) == {"timestamp", "intent", "entity", "resolved", "confidence", "sentiment"}
