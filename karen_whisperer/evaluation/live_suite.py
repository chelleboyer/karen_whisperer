"""Run one live eval suite: each case in a fresh session on the real voice backend, scored and reported.

Shared by ``evals/run_tool_selection.py``, ``run_agentic.py`` and ``run_groundedness.py``. This module
imports the harness, so import it only after ``evaluation.prepare_environment()``.
"""

import json
import asyncio
import argparse
import tempfile
from typing import Any
from pathlib import Path
from dataclasses import asdict
from collections.abc import Callable

from karen_whisperer import signals, upstream_hooks
from karen_whisperer.evaluation import report, scorers
from karen_whisperer.evaluation.judge import ClaudeJudge, build_judge
from karen_whisperer.evaluation.report import ScenarioRun, SuiteReport
from karen_whisperer.evaluation.harness import (
    TurnResult,
    RateLimited,
    ScriptedTools,
    ToolCallRecord,
    LiveRetailTools,
    RealtimeSession,
    send_lines,
    open_live_session,
    isolated_tool_environment,
)
from karen_whisperer.evaluation.scorers import Score, as_advisory
from karen_whisperer.evaluation.datasets import (
    LiveCase,
    Expectations,
    load_thresholds,
    load_agentic_cases,
    expand_seed_signals,
    load_groundedness_cases,
    load_tool_selection_cases,
)


LOADERS: dict[str, Callable[[], list[LiveCase]]] = {
    "tool_selection": load_tool_selection_cases,
    "agentic": load_agentic_cases,
    "groundedness": load_groundedness_cases,
}
JUDGED_SUITES = ("groundedness",)
# Safe to run for real in every case: they only touch the eval's throwaway data directory.
ALWAYS_LIVE = ("record_interaction_signal", "check_signal_aggregates", "escalate_to_slack")
# What the backend tools answer when a case scripts nothing for them, so a call the case did not
# expect still gets a realistic result instead of an empty one.
DEFAULT_TOOL_RESULTS: dict[str, dict[str, Any]] = {
    "lookup_product": {"found": False, "message": "No products found.", "products": []},
    "get_active_promos": {"has_promos": False, "message": "No active promotions right now.", "promos": []},
    "get_store_info": {"name": "Travel Center", "hours": "24/7", "status": "open"},
}
MAX_CONSECUTIVE_HARNESS_ERRORS = 3
# The hosted voice backend is a shared service that rate-limits new sessions: one or two sessions, then a
# "behavior_cooldown" of about fifteen minutes. So one session serves a whole suite and is wiped after
# every case, and a cooldown is waited out rather than worked around.
DEFAULT_PAUSE_S = 0.0
DEFAULT_MAX_WAIT_S = 1200.0
LATENCY_NOTE = (
    "Latency runs from the typed line to the first audio of the reply. It includes tool calls but not "
    "speech-to-text, so it under-states what a customer experiences."
)


def _expectation_scores(turns: list[TurnResult], expect: Expectations) -> list[Score]:
    """Score a conversation's tool calls against one set of expectations."""
    return [
        scorers.tools_called(turns, expect.must_call, expect.must_not_call, expect.any_of),
        scorers.tool_order(turns, expect.order),
        scorers.argument_checks(turns, expect.arguments),
        scorers.max_tool_calls(turns, expect.max_tool_calls),
    ]


def score_case(suite: str, case: LiveCase, turns: list[TurnResult]) -> list[Score]:
    """Return every deterministic score for one finished conversation.

    The two-sentence limit comes from the PRD and is not in the prompt, so it is advisory. Outside the
    groundedness suite the number check is advisory too: with live signal tools the model may fairly
    quote a guideline number from its prompt.
    """
    reply = " ".join(turn.reply for turn in turns if turn.reply)
    results = [call.result for call in scorers.all_calls(turns)]
    lengths = [scorers.reply_length_ok(turn.reply) for turn in turns]
    too_long = next((score for score in lengths if score.passed is False), None)
    length = too_long or next((score for score in lengths if score.passed), scorers.reply_length_ok(""))
    numbers = scorers.numbers_grounded(reply, results)
    return [
        *_expectation_scores(turns, case.expect),
        *[as_advisory(score) for score in _expectation_scores(turns, case.advisory)],
        scorers.facts_stated(reply, case.facts),
        scorers.abstains_when_not_found(reply, results),
        numbers if suite in JUDGED_SUITES else as_advisory(numbers),
        scorers.no_banned_phrases(reply),
        as_advisory(length),
    ]


async def _judge(
    judge: ClaudeJudge | None, case: LiveCase, turns: list[TurnResult]
) -> tuple[list[Score], dict[str, Any]]:
    """Ask the judge about one conversation. A skipped judgement adds no score and is recorded as skipped."""
    reply = " ".join(turn.reply for turn in turns if turn.reply)
    if judge is None or judge.disabled_reason:
        return [], {"skipped": judge.disabled_reason if judge else "judge not available"}
    if not reply:
        return [], {"skipped": "no reply to judge"}
    results = [call.result for call in scorers.all_calls(turns)]
    verdict = await asyncio.to_thread(judge.judge, " / ".join(case.turns), results, reply)
    if verdict is None:
        return [], {"skipped": judge.disabled_reason or "judge returned no verdict"}
    claims = "; ".join(verdict.unsupported_claims)
    return [
        Score("grounded", verdict.grounded, claims or verdict.reasoning),
        as_advisory(Score("answers_question", verdict.answers_question, verdict.reasoning)),
        as_advisory(Score("tone_appropriate", verdict.tone_appropriate, verdict.reasoning)),
    ], verdict.model_dump()


def _read_json(path: Path) -> Any:
    """Return the JSON in ``path``, or ``None`` when the file does not exist."""
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None


async def run_case(
    suite: str, case: LiveCase, session: RealtimeSession, judge: ClaudeJudge | None, repeat: int
) -> ScenarioRun:
    """Run one case through an open, clean session with a fresh data directory, then score it."""
    with isolated_tool_environment() as data_dir:
        seeded = expand_seed_signals(case.seed_signals, signals.utc_now())
        if seeded:
            signals.save_signals(seeded)
        scripted = {
            name: result
            for name, result in {**DEFAULT_TOOL_RESULTS, **case.tools}.items()
            if name not in case.live_tools
        }
        session.tools = LiveRetailTools(data_dir, live={*ALWAYS_LIVE, *case.live_tools}, scripted=scripted)
        turns = await send_lines(case.turns, session)
        extra = {
            "signals_seeded": len(seeded),
            "signals_after": len(_read_json(data_dir / "signals.json") or []),
            "escalations_saved": _read_json(data_dir / "escalations.json") or [],
        }

    run = ScenarioRun(case.id, turns=[asdict(turn) for turn in turns], repeat=repeat, extra=extra)
    run.error = next((turn.error for turn in turns if turn.error), None)
    if run.error:
        return run
    run.scores = score_case(suite, case, turns)
    if suite in JUDGED_SUITES:
        judge_scores, run.judge = await _judge(judge, case, turns)
        run.scores += judge_scores
    return run


class SessionPool:
    """Keep one voice session open for the suite, and replace it when it fails or cannot be wiped."""

    def __init__(self, instance_path: Path, max_wait_s: float) -> None:
        """Take the empty instance directory for the prompt and the longest rate-limit wait to accept."""
        self._instance_path = instance_path
        self._max_wait_s = max_wait_s
        self._session: RealtimeSession | None = None
        self.opened = 0

    async def _open(self) -> RealtimeSession:
        """Allocate a session. When the backend rate-limits us, wait as long as it asks, then try once more."""
        try:
            return await open_live_session(ScriptedTools(), self._instance_path)
        except RateLimited as limited:
            if limited.retry_after_s > self._max_wait_s:
                raise
            print(f"  {limited}. Waiting, then trying again...", flush=True)
            await asyncio.sleep(limited.retry_after_s + 5)
        return await open_live_session(ScriptedTools(), self._instance_path)

    async def get(self) -> RealtimeSession:
        """Return the open session, opening one if needed. Raises ``RateLimited`` when the wait is too long."""
        if self._session is None:
            session = await self._open()
            await session.__aenter__()
            self._session = session
            self.opened += 1
        return self._session

    async def close(self) -> None:
        """Close the open session, if any."""
        session, self._session = self._session, None
        if session is not None:
            try:
                await session.__aexit__(None, None, None)
            except Exception as exc:
                print(f"  (closing a session failed: {exc})", flush=True)


async def run_cases(
    suite: str,
    cases: list[LiveCase],
    judge: ClaudeJudge | None,
    repeats: int,
    pause_s: float = DEFAULT_PAUSE_S,
    max_wait_s: float = DEFAULT_MAX_WAIT_S,
    fresh_session: bool = False,
) -> tuple[list[ScenarioRun], list[str], int]:
    """Run every case ``repeats`` times, one after another. Returns the runs, notes, and sessions opened.

    By default one session serves the whole suite and is wiped after every case; a session whose wipe
    the backend did not confirm is replaced. With ``fresh_session`` every case gets its own session.
    Stops early when the backend keeps failing or asks for a longer wait than ``max_wait_s``.
    """
    runs: list[ScenarioRun] = []
    notes: list[str] = []
    consecutive_errors = 0
    with tempfile.TemporaryDirectory(prefix="karen_whisperer_eval_instance_") as instance:
        pool = SessionPool(Path(instance), max_wait_s)
        try:
            for repeat in range(1, repeats + 1):
                for case in cases:
                    if runs and pause_s > 0:
                        await asyncio.sleep(pause_s)
                    try:
                        session = await pool.get()
                    except RateLimited as limited:
                        runs.append(ScenarioRun(case.id, repeat=repeat, error=str(limited)))
                        notes.append(f"Stopped at {case.id} (repeat {repeat}): {limited}. Run again later.")
                        print(f"  [{repeat}/{repeats}] {case.id}: ERROR  {limited}", flush=True)
                        return runs, notes, pool.opened
                    except Exception as exc:
                        run = ScenarioRun(
                            case.id, repeat=repeat, error=f"could not open a session: {type(exc).__name__}: {exc}"
                        )
                    else:
                        run = await run_case(suite, case, session, judge, repeat)
                        wiped = False if run.error or fresh_session else await session.reset()
                        run.extra.update(session_number=pool.opened, session_wiped=wiped)
                        if not wiped:
                            await pool.close()
                            if not run.error and not fresh_session:
                                notes.append(
                                    f"Session replaced after {case.id}: the backend did not confirm the wipe."
                                )
                    runs.append(run)
                    state = "ERROR" if run.error else {True: "pass", False: "FAIL", None: "n/a"}[run.passed]
                    called = [call["name"] for turn in run.turns for call in turn["tool_calls"]]
                    print(
                        f"  [{repeat}/{repeats}] {case.id}: {state}  tools={called}"
                        + (f"  {run.error}" if run.error else ""),
                        flush=True,
                    )
                    consecutive_errors = consecutive_errors + 1 if run.error else 0
                    if consecutive_errors >= MAX_CONSECUTIVE_HARNESS_ERRORS:
                        notes.append(f"Stopped after {consecutive_errors} harness errors in a row.")
                        return runs, notes, pool.opened
        finally:
            await pool.close()
    return runs, notes, pool.opened


async def rescore(suite: str, path: Path, cases: list[LiveCase], judge: ClaudeJudge | None) -> SuiteReport:
    """Score the conversations recorded in an earlier report again, without contacting the voice backend.

    Use it after changing a scorer or a dataset expectation, or to add the judge's verdicts once
    Anthropic credentials are available. Recorded harness errors are kept as they were.
    """
    recorded = json.loads(path.read_text(encoding="utf-8"))
    by_id = {case.id: case for case in cases}
    rescored = SuiteReport(suite, recorded["started_at"], notes=[LATENCY_NOTE, f"Re-scored from {path.name}."])
    rescored.runtime = {**recorded.get("runtime", {}), "rescored_from": path.name, "judge_model": None}
    for old in recorded["runs"]:
        case = by_id.get(old["scenario_id"])
        if case is None:
            continue
        turns = [
            TurnResult(**{**turn, "tool_calls": [ToolCallRecord(**call) for call in turn["tool_calls"]]})
            for turn in old["turns"]
        ]
        run = ScenarioRun(case.id, turns=old["turns"], repeat=old["repeat"], error=old["error"], extra=old["extra"])
        if not run.error:
            run.scores = score_case(suite, case, turns)
            if suite in JUDGED_SUITES:
                judge_scores, run.judge = await _judge(judge, case, turns)
                run.scores += judge_scores
        rescored.runs.append(run)
    if judge and not judge.disabled_reason:
        rescored.runtime["judge_model"] = judge.model
    return rescored


def main(suite: str, argv: list[str] | None = None) -> int:
    """Run one live suite from the command line and return the exit code (0 pass, 1 threshold missed, 2 could not run)."""
    parser = argparse.ArgumentParser(description=f"Run the {suite} eval against the real voice backend.")
    parser.add_argument("--only", action="append", default=[], metavar="ID", help="Run only this case id. Repeatable.")
    parser.add_argument("--repeat", type=int, default=1, help="Run every case this many times (default 1).")
    parser.add_argument("--no-judge", action="store_true", help="Skip the Claude judge even when it is available.")
    parser.add_argument("--output", type=Path, help="Write the report here instead of evals/results/.")
    parser.add_argument(
        "--pause",
        type=float,
        default=DEFAULT_PAUSE_S,
        metavar="SECONDS",
        help=f"Wait between cases (default {DEFAULT_PAUSE_S:g}).",
    )
    parser.add_argument(
        "--fresh-session",
        action="store_true",
        help="Open a new session for every case instead of wiping one. Slow: the backend rate-limits new sessions.",
    )
    parser.add_argument(
        "--max-wait",
        type=float,
        default=DEFAULT_MAX_WAIT_S,
        metavar="SECONDS",
        help=f"Longest rate-limit cooldown to sit out before giving up (default {DEFAULT_MAX_WAIT_S:g}).",
    )
    parser.add_argument(
        "--rescore",
        type=Path,
        metavar="REPORT",
        help="Score the conversations recorded in this report again instead of running new ones.",
    )
    args = parser.parse_args(argv)

    cases = LOADERS[suite]()
    if args.only:
        unknown = sorted(set(args.only) - {case.id for case in cases})
        if unknown:
            parser.error(f"no such case in {suite}: {unknown}")
        cases = [case for case in cases if case.id in args.only]

    judge = build_judge() if suite in JUDGED_SUITES and not args.no_judge else None
    if args.rescore:
        suite_report = asyncio.run(rescore(suite, args.rescore, cases, judge))
        return _finish(suite, suite_report, judge, args)
    suite_report = SuiteReport(suite, report.utc_timestamp(), notes=[LATENCY_NOTE])
    print(f"Running {len(cases)} {suite} case(s) x {args.repeat} against the voice backend...")
    suite_report.runs, notes, sessions_opened = asyncio.run(
        run_cases(
            suite,
            cases,
            judge,
            max(1, args.repeat),
            pause_s=args.pause,
            max_wait_s=args.max_wait,
            fresh_session=args.fresh_session,
        )
    )
    suite_report.notes += notes
    suite_report.runtime = {
        **upstream_hooks.describe_runtime(),
        "repeats": args.repeat,
        "session_mode": "new session per case" if args.fresh_session else "one session, wiped after every case",
        "sessions_opened": sessions_opened,
        "judge_model": judge.model if judge and not judge.disabled_reason else None,
    }
    return _finish(suite, suite_report, judge, args)


def _finish(suite: str, suite_report: SuiteReport, judge: ClaudeJudge | None, args: argparse.Namespace) -> int:
    """Add the judge note, apply thresholds, write and print the report, and return the exit code."""
    if suite in JUDGED_SUITES and (judge is None or judge.disabled_reason):
        reason = (
            "--no-judge"
            if args.no_judge
            else (judge.disabled_reason if judge else "anthropic or its credentials are missing")
        )
        suite_report.notes.append(f"Judge skipped ({reason}): groundedness rests on the deterministic checks only.")
    report.finish(suite_report, load_thresholds(suite))

    path = report.write(suite_report, output=args.output)
    report.print_summary(suite_report)
    print(f"\nReport: {path}")
    return report.exit_code(suite_report)
