"""Eval reports: aggregate scores, write the JSON report, print a summary and apply thresholds.

This module does not import the conversation app; the runner passes the runtime description in.
"""

import json
import math
import statistics
from typing import Any
from pathlib import Path
from datetime import datetime, timezone
from dataclasses import field, asdict, dataclass

from karen_whisperer.evaluation.scorers import Score
from karen_whisperer.evaluation.datasets import EVALS_DIR


RESULTS_DIR = EVALS_DIR / "results"
LOWER_IS_BETTER_SUFFIXES = ("_ms",)  # latency thresholds are ceilings; every other threshold is a floor
EXIT_OK, EXIT_THRESHOLD_MISSED, EXIT_COULD_NOT_RUN = 0, 1, 2


def utc_timestamp() -> str:
    """Return the current UTC time as an ISO string."""
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@dataclass
class ScenarioRun:
    """One run of one scenario: its scores and everything recorded while it ran.

    ``error`` is a harness failure (no session, timeout, backend error). Such a run says nothing about
    the model, so it has no pass/fail and is counted separately.
    """

    scenario_id: str
    scores: list[Score] = field(default_factory=list)
    turns: list[dict[str, Any]] = field(default_factory=list)
    repeat: int = 1
    error: str | None = None
    judge: dict[str, Any] | None = None
    extra: dict[str, Any] = field(default_factory=dict)

    @property
    def passed(self) -> bool | None:
        """Return whether every evaluable, non-advisory score passed; ``None`` when nothing was evaluable."""
        if self.error:
            return None
        decisive = [score.passed for score in self.scores if score.passed is not None and not score.advisory]
        return all(decisive) if decisive else None

    def failures(self) -> list[Score]:
        """Return the scores that failed, advisory ones included."""
        return [score for score in self.scores if score.passed is False]


@dataclass
class SuiteReport:
    """Everything one eval run produced, as written to ``evals/results/``."""

    suite: str
    started_at: str
    finished_at: str = ""
    runtime: dict[str, Any] = field(default_factory=dict)
    metrics: dict[str, Any] = field(default_factory=dict)
    thresholds: dict[str, float | None] = field(default_factory=dict)
    threshold_misses: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    runs: list[ScenarioRun] = field(default_factory=list)

    def to_json(self) -> dict[str, Any]:
        """Return the report as plain JSON data, with each run's pass/fail included."""
        data = asdict(self)
        for run, run_data in zip(self.runs, data["runs"]):
            run_data["passed"] = run.passed
        return data


def _percentile(values: list[int], fraction: float) -> int | None:
    """Return the nearest-rank percentile of ``values``, or ``None`` when there are none."""
    if not values:
        return None
    ordered = sorted(values)
    return ordered[max(0, math.ceil(fraction * len(ordered)) - 1)]


def aggregate(runs: list[ScenarioRun], extra_metrics: dict[str, Any] | None = None) -> dict[str, Any]:
    """Compute the suite metrics from its runs.

    ``scenario_pass_rate`` is the mean over scenarios of each scenario's pass rate across its repeats.
    Every score key gets ``<key>_pass_rate`` over the runs where it was evaluable. Harness errors are
    counted, not treated as model failures.
    """
    by_scenario: dict[str, list[bool]] = {}
    by_key: dict[str, list[bool]] = {}
    latencies: list[int] = []
    for run in runs:
        by_scenario.setdefault(run.scenario_id, [])
        if run.error:
            continue
        if run.passed is not None:
            by_scenario[run.scenario_id].append(run.passed)
        for score in run.scores:
            if score.passed is not None:
                by_key.setdefault(score.key, []).append(score.passed)
        latencies += [turn["latency_ms"] for turn in run.turns if turn.get("latency_ms") is not None]

    rates = [statistics.fmean(outcomes) for outcomes in by_scenario.values() if outcomes]
    judged = [run.judge for run in runs if run.judge is not None]
    metrics: dict[str, Any] = {
        "scenarios": len(by_scenario),
        "runs": len(runs),
        "harness_errors": sum(1 for run in runs if run.error),
        "scenario_pass_rate": statistics.fmean(rates) if rates else None,
        "median_latency_ms": _percentile(latencies, 0.5),
        "p90_latency_ms": _percentile(latencies, 0.9),
        "judge_verdicts": sum(1 for verdict in judged if "skipped" not in verdict),
        "judge_skipped": sum(1 for verdict in judged if "skipped" in verdict),
    }
    for key, outcomes in sorted(by_key.items()):
        metrics[f"{key}_pass_rate"] = statistics.fmean(outcomes)
    metrics.update(extra_metrics or {})
    return metrics


def check_thresholds(metrics: dict[str, Any], thresholds: dict[str, float | None]) -> list[str]:
    """Return one line per missed threshold. A threshold of ``None`` is report-only and never missed."""
    misses: list[str] = []
    for key, threshold in thresholds.items():
        if threshold is None:
            continue
        value = metrics.get(key)
        if value is None:
            misses.append(f"{key}: no value measured (threshold {threshold:g})")
        elif key.endswith(LOWER_IS_BETTER_SUFFIXES):
            if value > threshold:
                misses.append(f"{key}: {value:g} is above the limit of {threshold:g}")
        elif value < threshold:
            misses.append(f"{key}: {value:.3f} is below the threshold of {threshold:g}")
    return misses


def finish(
    report: SuiteReport, thresholds: dict[str, float | None], extra_metrics: dict[str, Any] | None = None
) -> None:
    """Stamp the end time and fill in the report's metrics and threshold misses."""
    report.finished_at = utc_timestamp()
    report.metrics = aggregate(report.runs, extra_metrics)
    report.thresholds = dict(thresholds)
    report.threshold_misses = check_thresholds(report.metrics, thresholds)


def exit_code(report: SuiteReport) -> int:
    """Return 0 when every threshold is met, 1 when one is missed, 2 when the eval could not run properly."""
    if not report.runs or report.metrics.get("harness_errors"):
        return EXIT_COULD_NOT_RUN
    return EXIT_THRESHOLD_MISSED if report.threshold_misses else EXIT_OK


def write(report: SuiteReport, results_dir: Path | None = None, output: Path | None = None) -> Path:
    """Write the report as ``<suite>-<UTC timestamp>.json`` and ``<suite>-latest.json``; return the first."""
    text = json.dumps(report.to_json(), indent=2, ensure_ascii=False, default=str) + "\n"
    if output is not None:
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(text, encoding="utf-8")
        return output
    results_dir = results_dir or RESULTS_DIR
    results_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    path = results_dir / f"{report.suite}-{stamp}.json"
    path.write_text(text, encoding="utf-8")
    (results_dir / f"{report.suite}-latest.json").write_text(text, encoding="utf-8")
    return path


def _format(value: Any) -> str:
    """Format one metric value for the printed summary."""
    if value is None:
        return "n/a"
    return f"{value:.3f}" if isinstance(value, float) else str(value)


def print_summary(report: SuiteReport) -> None:
    """Print the metrics, every failed check, harness errors and threshold misses."""
    print(f"\n=== {report.suite} ===")
    for key in ("profile", "prompt_version", "model_version", "session_mode", "sessions_opened", "judge_model"):
        if report.runtime.get(key) is not None:
            print(f"  {key}: {report.runtime[key]}")
    for key, value in report.metrics.items():
        threshold = report.thresholds.get(key)
        if value is None and threshold is None:
            continue
        print(f"  {key}: {_format(value)}" + (f"   (threshold {threshold:g})" if threshold is not None else ""))
    for note in report.notes:
        print(f"  note: {note}")

    failed = [run for run in report.runs if run.failures() or run.error]
    if failed:
        print("\n  Failed checks:")
    for run in failed:
        label = f"{run.scenario_id}" + (f" #{run.repeat}" if run.repeat > 1 else "")
        if run.error:
            print(f"    {label}: HARNESS ERROR  {run.error}")
        for score in run.failures():
            print(f"    {label}: {score.key}{' (advisory)' if score.advisory else ''}  {score.detail}")
    for miss in report.threshold_misses:
        print(f"  THRESHOLD MISSED  {miss}")
