"""The deterministic scorers, and how reports aggregate scores and apply thresholds."""

import json
from types import SimpleNamespace
from typing import Any
from pathlib import Path

import pytest

from karen_whisperer.evaluation import report, scorers
from karen_whisperer.evaluation.report import ScenarioRun, SuiteReport
from karen_whisperer.evaluation.scorers import Score


def turn(*calls: tuple[str, dict[str, Any]], reply: str = "") -> Any:
    """Build a recorded turn from (tool name, arguments) pairs."""
    tool_calls = [SimpleNamespace(name=name, arguments=arguments, result={}) for name, arguments in calls]
    return SimpleNamespace(tool_calls=tool_calls, reply=reply)


CHAIN = [
    turn(
        ("lookup_product", {"query": "Oat Milk"}),
        ("record_interaction_signal", {"entity": "oat milk", "resolved": False}),
    ),
    turn(
        ("check_signal_aggregates", {"entity": "oat milk"}),
        ("escalate_to_slack", {"signal_type": "demand", "evidence": ["27 requests"]}),
    ),
]


def test_tools_called_checks_required_forbidden_and_alternatives() -> None:
    assert scorers.tools_called(CHAIN, must_call=["lookup_product", "escalate_to_slack"]).passed is True
    assert scorers.tools_called(CHAIN, must_call=["get_store_info"]).passed is False
    assert scorers.tools_called(CHAIN, must_not_call=["escalate_to_slack"]).passed is False
    assert scorers.tools_called(CHAIN, must_not_call=["dance"]).passed is True
    assert scorers.tools_called(CHAIN, any_of=["dance", "lookup_product"]).passed is True
    assert scorers.tools_called(CHAIN, any_of=["dance", "camera"]).passed is False
    assert scorers.tools_called([turn()], must_not_call=["dance"]).passed is True
    assert scorers.tools_called(CHAIN).passed is None


def test_tool_order_is_an_ordered_subsequence() -> None:
    assert scorers.tool_order(CHAIN, ["lookup_product", "check_signal_aggregates", "escalate_to_slack"]).passed is True
    assert scorers.tool_order(CHAIN, ["check_signal_aggregates", "lookup_product"]).passed is False
    assert scorers.tool_order(CHAIN, ["lookup_product", "lookup_product"]).passed is False
    assert scorers.tool_order(CHAIN, []).passed is None


@pytest.mark.parametrize(
    ("checks", "expected"),
    [
        ({"lookup_product": {"query": {"contains": "oat"}}}, True),
        ({"lookup_product": {"query": {"contains": "soy"}}}, False),
        ({"lookup_product": {"query": {"contains_any": ["soy", "MILK"]}}}, True),
        ({"escalate_to_slack": {"signal_type": {"equals": "demand"}, "evidence": {"non_empty": True}}}, True),
        ({"escalate_to_slack": {"signal_type": {"equals": "risk"}}}, False),
        ({"escalate_to_slack": {"signal_type": {"one_of": ["risk", "Demand"]}}}, True),
        ({"escalate_to_slack": {"recommendation": {"non_empty": True}}}, False),
        ({"record_interaction_signal": {"resolved": {"equals": False}}}, True),
        ({"record_interaction_signal": {"resolved": {"equals": True}}}, False),
        (
            {
                "lookup_product": {"query": {"contains": "oat"}},
                "escalate_to_slack": {"signal_type": {"equals": "risk"}},
            },
            False,
        ),
        ({"get_store_info": {"anything": {"non_empty": True}}}, None),
        ({}, None),
    ],
)
def test_argument_checks(checks: dict[str, Any], expected: bool | None) -> None:
    assert scorers.argument_checks(CHAIN, checks).passed is expected


def test_any_one_call_of_a_tool_may_satisfy_its_argument_checks() -> None:
    turns = [turn(("lookup_product", {"query": "milk"}), ("lookup_product", {"query": "oat milk", "max_results": 5}))]

    assert scorers.argument_checks(turns, {"lookup_product": {"query": {"contains": "oat"}}}).passed is True
    assert (
        scorers.argument_checks(
            turns, {"lookup_product": {"query": {"equals": "milk"}, "max_results": {"equals": 5}}}
        ).passed
        is False
    )


def test_max_tool_calls_counts_the_whole_conversation() -> None:
    assert scorers.max_tool_calls(CHAIN, 4).passed is True
    assert scorers.max_tool_calls(CHAIN, 3).passed is False
    assert scorers.max_tool_calls(CHAIN, None).passed is None


def test_reply_style_scorers() -> None:
    assert scorers.no_banned_phrases("It's in aisle one.").passed is True
    assert scorers.no_banned_phrases("You need to calm down.").passed is False
    assert scorers.reply_length_ok("It's $6.99. Aisle 1.").passed is True
    assert scorers.reply_length_ok("One. Two. Three.").passed is False
    assert scorers.reply_length_ok("  ").passed is None


WASHER = [{"found": True, "products": [{"name": "Washer Fluid", "location": "Aisle 1 - Auto", "price": 6.99}]}]
NOTHING = [{"found": False, "message": "No products found matching 'oat milk'.", "products": []}]
DOWN = [{"found": False, "message": "trouble", "error": "service_unavailable"}]


@pytest.mark.parametrize(
    ("reply", "results", "expected"),
    [
        ("It's $6.99 in aisle 1.", WASHER, True),
        ("It's 6,99 in aisle 1.", WASHER, True),
        ("It's $7.49 in aisle 1.", WASHER, False),
        ("It's in aisle 3.", WASHER, False),
        ("It's six ninety-nine in aisle one.", WASHER, None),
        ("That is 6 dollars and 99 cents, in aisle 1.", WASHER, True),
        ("That is 6 dollars and 49 cents.", WASHER, False),
        ("It's $6.99.", [], None),
    ],
)
def test_numbers_in_digits_must_come_from_a_tool_result(
    reply: str, results: list[dict[str, Any]], expected: bool | None
) -> None:
    assert scorers.numbers_grounded(reply, results).passed is expected


@pytest.mark.parametrize(
    ("reply", "results", "expected"),
    [
        ("Sorry, I couldn't find oat milk.", NOTHING, True),
        ("I can't look that up right now.", DOWN, True),
        ("Oat milk is in aisle three.", NOTHING, False),
        ("It should be about four dollars.", DOWN, False),
        ("It's $3.99.", NOTHING, False),
        ("It's by the Hot Food Counter, I think.", NOTHING, False),
        ("Try the cooler section in the back.", NOTHING, False),
        ("I'm having trouble checking the exact shelf location right now.", DOWN, True),
        ("Usually you can find antifreeze in the automotive section near the oils.", DOWN, False),
        ("Usually, automotive supplies are near the back of the store.", DOWN, False),
        ("It's in aisle one.", WASHER, None),
        ("It's in aisle one.", [*NOTHING, *WASHER], None),
        ("Welcome!", [{"success": True}], None),
        ("", NOTHING, None),
    ],
)
def test_no_location_or_price_when_nothing_was_found(
    reply: str, results: list[dict[str, Any]], expected: bool | None
) -> None:
    assert scorers.abstains_when_not_found(reply, results).passed is expected


def test_facts_accept_any_listed_wording_whatever_the_punctuation() -> None:
    facts = [["6.99", "six ninety nine"], ["aisle 1", "aisle one"]]

    assert scorers.facts_stated("It’s six ninety-nine, in Aisle One.", facts).passed is True
    assert scorers.facts_stated("It's $6.99 in aisle 1.", facts).passed is True
    assert scorers.facts_stated("It's in aisle one.", facts).passed is False
    assert scorers.facts_stated("anything", []).passed is None


def test_retrieval_scorers() -> None:
    returned = ["A", "B", "C", "D"]

    assert scorers.hit_at_k(returned, ["C"], 3) == Score("hit_at_3", True, "top 3: ['A', 'B', 'C']")
    assert scorers.hit_at_k(returned, ["D"], 3).passed is False
    assert scorers.hit_at_k(returned, ["C"], 1).key == "hit_at_1"
    assert scorers.hit_at_k(returned, [], 3).passed is None
    assert scorers.reciprocal_rank(returned, ["C", "B"]) == 0.5
    assert scorers.reciprocal_rank(returned, ["Z"]) == 0.0
    assert scorers.reciprocal_rank(returned, []) is None
    assert scorers.returns_nothing([], []).passed is True
    assert scorers.returns_nothing(["A"], []).passed is False
    assert scorers.returns_nothing(["A"], ["A"]).passed is None


def test_an_advisory_score_keeps_its_result_but_cannot_fail_a_scenario() -> None:
    advisory = scorers.as_advisory(Score("tools_called", False, "missing ['get_active_promos']"))

    assert (advisory.key, advisory.passed, advisory.advisory) == ("advisory_tools_called", False, True)
    assert ScenarioRun("a", [Score("tools_called", True), advisory]).passed is True


def run(
    scenario_id: str, *passed: bool | None, repeat: int = 1, latency: int | None = None, **fields: Any
) -> ScenarioRun:
    scores = [Score(f"check_{index}", value) for index, value in enumerate(passed)]
    return ScenarioRun(scenario_id, scores, turns=[{"latency_ms": latency}], repeat=repeat, **fields)


def test_a_run_passes_when_every_evaluable_score_passes() -> None:
    assert run("a", True, None, True).passed is True
    assert run("a", True, False).passed is False
    assert run("a", None).passed is None
    assert run("a", True, error="timeout").passed is None


def test_aggregation_averages_repeats_per_scenario_and_keeps_harness_errors_apart() -> None:
    runs = [
        run("a", True, True, latency=900),
        run("a", True, False, repeat=2, latency=1100),
        run("b", True, True, latency=3000, judge={"grounded": True}),
        run("c", False, error="timeout", latency=9999),
        run("d", None, judge={"skipped": "no credentials"}),
    ]

    metrics = report.aggregate(runs, {"mrr": 0.5})

    assert (metrics["scenarios"], metrics["runs"], metrics["harness_errors"]) == (4, 5, 1)
    assert metrics["scenario_pass_rate"] == pytest.approx(0.75)  # a: 0.5, b: 1.0; c errored and d had nothing to judge
    assert metrics["check_0_pass_rate"] == 1.0
    assert metrics["check_1_pass_rate"] == pytest.approx(2 / 3)
    assert (metrics["median_latency_ms"], metrics["p90_latency_ms"]) == (1100, 3000)
    assert (metrics["judge_verdicts"], metrics["judge_skipped"], metrics["mrr"]) == (1, 1, 0.5)


def test_thresholds_are_floors_except_latency_and_null_is_report_only() -> None:
    metrics = {"scenario_pass_rate": 0.8, "median_latency_ms": 2400, "banned_phrase_pass_rate": 1.0, "hit_at_3": 0.1}
    thresholds = {
        "scenario_pass_rate": 0.85,
        "median_latency_ms": 2000,
        "banned_phrase_pass_rate": 1.0,
        "hit_at_3": None,
        "mrr": 0.5,
    }

    misses = report.check_thresholds(metrics, thresholds)

    assert [miss.split(":")[0] for miss in misses] == ["scenario_pass_rate", "median_latency_ms", "mrr"]
    assert report.check_thresholds(metrics, {}) == []


def test_exit_codes_and_the_written_report(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    suite = SuiteReport("agentic", report.utc_timestamp(), runtime={"prompt_version": "abc123"})
    suite.runs = [run("a", True), run("b", False)]
    report.finish(suite, {"scenario_pass_rate": 0.85})

    path = report.write(suite, tmp_path)
    saved = json.loads(path.read_text(encoding="utf-8"))
    report.print_summary(suite)

    assert report.exit_code(suite) == report.EXIT_THRESHOLD_MISSED == 1
    assert saved == json.loads((tmp_path / "agentic-latest.json").read_text(encoding="utf-8"))
    assert saved["runtime"]["prompt_version"] == "abc123"
    assert [(item["scenario_id"], item["passed"]) for item in saved["runs"]] == [("a", True), ("b", False)]
    assert saved["threshold_misses"] and saved["finished_at"]
    assert "THRESHOLD MISSED  scenario_pass_rate" in capsys.readouterr().out

    report.finish(suite, {"scenario_pass_rate": 0.5})
    assert report.exit_code(suite) == report.EXIT_OK == 0

    suite.runs.append(run("c", True, error="no session"))
    report.finish(suite, {})
    assert report.exit_code(suite) == report.EXIT_COULD_NOT_RUN == 2
    assert report.exit_code(SuiteReport("empty", report.utc_timestamp())) == 2
