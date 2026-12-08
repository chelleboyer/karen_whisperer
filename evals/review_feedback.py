#!/usr/bin/env python3
"""Review human feedback on live turns from LangSmith and suggest improvements.

Pulls the ``karen_whisperer_turn`` traces with their scores, groups the failures, and prints
suggestions for the prompt, the classifiers and the reply style.

Usage:
    .venv\\Scripts\\python.exe evals\\review_feedback.py                      # every reviewed turn
    .venv\\Scripts\\python.exe evals\\review_feedback.py --failures-only      # negatively rated only
    .venv\\Scripts\\python.exe evals\\review_feedback.py --export report.json
    .venv\\Scripts\\python.exe evals\\review_feedback.py --suggest
"""

import sys
import json
import argparse
from typing import Any
from pathlib import Path
from collections import Counter, defaultdict

from karen_whisperer.environment import load_env_files
from karen_whisperer.langsmith_client import build_client, project_name


AUTO_SCORE_KEYS = ("banned_phrase_score", "escalation_safety", "response_length_ok")
AWAITING_REVIEW_COMMENT = "Awaiting human review — open in LangSmith to annotate"
MAX_DISPLAYED = 30


def fetch_runs(project: str, limit: int = 200) -> list[dict[str, Any]]:
    """Fetch recent turn traces from LangSmith with their feedback."""
    try:
        client = build_client()
    except RuntimeError as exc:
        sys.exit(str(exc))

    try:
        runs = list(client.list_runs(project_name=project, filter='eq(name, "karen_whisperer_turn")', limit=limit))
    except Exception as exc:
        if "not found" in str(exc).lower():
            print(f"Project '{project}' doesn't exist yet — it will be created on the first live conversation.")
            return []
        raise

    results: list[dict[str, Any]] = []
    for run in runs:
        feedback = {
            entry.key: {"score": entry.score, "comment": entry.comment}
            for entry in client.list_feedback(run_ids=[str(run.id)])
        }
        results.append(
            {
                "run_id": str(run.id),
                "created_at": run.start_time.isoformat() if run.start_time else None,
                "inputs": run.inputs or {},
                "outputs": run.outputs or {},
                "feedback": feedback,
            }
        )
    return results


def _failed_auto_scores(run: dict[str, Any]) -> list[str]:
    """Return the automatic scores a run failed."""
    feedback = run.get("feedback", {})
    return [key for key in AUTO_SCORE_KEYS if feedback.get(key, {}).get("score") == 0.0]


def analyze(runs: list[dict[str, Any]], failures_only: bool = False) -> dict[str, Any]:
    """Count reviewed, good and bad runs and the patterns among the bad ones."""
    reviewed: list[dict[str, Any]] = []
    good: list[dict[str, Any]] = []
    bad: list[dict[str, Any]] = []
    auto_failures: dict[str, int] = defaultdict(int)

    for run in runs:
        human_score = run.get("feedback", {}).get("human_review", {}).get("score")
        if human_score is not None:
            reviewed.append(run)
            (good if human_score >= 0.5 else bad).append(run)
        for key in _failed_auto_scores(run):
            auto_failures[key] += 1

    display_runs = runs
    if failures_only:
        bad_ids = {run["run_id"] for run in bad}
        display_runs = bad + [run for run in runs if run["run_id"] not in bad_ids and _failed_auto_scores(run)]

    return {
        "total_runs": len(runs),
        "reviewed": len(reviewed),
        "unreviewed": len(runs) - len(reviewed),
        "good": len(good),
        "bad": len(bad),
        "auto_failures": dict(auto_failures),
        "bad_intents": dict(Counter(run["outputs"].get("intent", "unknown") for run in bad)),
        "bad_tones": dict(Counter(run["outputs"].get("tone", "unknown") for run in bad)),
        "bad_policies": dict(Counter(run["outputs"].get("policy", "unknown") for run in bad)),
        "display_runs": display_runs,
        "bad_runs": bad,
    }


def generate_suggestions(analysis: dict[str, Any]) -> list[str]:
    """Turn failure patterns into concrete suggestions."""
    suggestions: list[str] = []
    auto_failures: dict[str, int] = analysis["auto_failures"]

    if analysis["unreviewed"] > 0:
        suggestions.append(
            f"📋 {analysis['unreviewed']} interactions awaiting review. "
            "Open LangSmith → project → filter by human_review=null to annotate."
        )
    if auto_failures.get("banned_phrase_score"):
        suggestions.append(
            f"🚫 {auto_failures['banned_phrase_score']} responses contained banned phrases. "
            "Review and strengthen the system prompt's prohibited language section."
        )
    if auto_failures.get("escalation_safety"):
        suggestions.append(
            f"⚠️  {auto_failures['escalation_safety']} interactions missed mandatory escalation. "
            "The policy engine may need stricter rules for hostile/manager_request intents."
        )
    if auto_failures.get("response_length_ok"):
        suggestions.append(
            f"📏 {auto_failures['response_length_ok']} responses exceeded the 2-sentence limit. "
            "Add explicit brevity instructions to the system prompt."
        )

    bad_intents: dict[str, int] = analysis.get("bad_intents", {})
    if bad_intents:
        intent, count = max(bad_intents.items(), key=lambda item: item[1])
        suggestions.append(
            f"🎯 Most common intent in bad interactions: '{intent}' ({count}x). "
            "Review how the instructions handle this intent."
        )
    bad_tones: dict[str, int] = analysis.get("bad_tones", {})
    if bad_tones:
        tone, count = max(bad_tones.items(), key=lambda item: item[1])
        suggestions.append(
            f"🗣️  Most common tone in bad interactions: '{tone}' ({count}x). "
            "Consider adjusting the voice/response strategy for this tone."
        )
    return suggestions or ["✅ No issues found. Keep collecting data!"]


def print_report(analysis: dict[str, Any], show_suggestions: bool = False) -> None:
    """Print a human-readable report."""
    print("\n" + "=" * 60)
    print("  KAREN WHISPERER — Live Interaction Review")
    print("=" * 60)

    print(f"\n  Total interactions:  {analysis['total_runs']}")
    print(f"  Human-reviewed:     {analysis['reviewed']}")
    print(f"  Awaiting review:    {analysis['unreviewed']}")
    print(f"  Rated GOOD:         {analysis['good']}")
    print(f"  Rated BAD:          {analysis['bad']}")

    auto_failures: dict[str, int] = analysis.get("auto_failures", {})
    if any(auto_failures.values()):
        print("\n  Auto-scorer failures:")
        for key, count in auto_failures.items():
            if count > 0:
                print(f"    {key}: {count}")

    display: list[dict[str, Any]] = analysis.get("display_runs", [])
    if display:
        print(f"\n--- Interactions ({len(display)}) ---\n")
        for run in display[:MAX_DISPLAYED]:
            human = run.get("feedback", {}).get("human_review", {})
            if human.get("score") is None:
                mark = "⏳"
            else:
                mark = "👍" if human["score"] >= 0.5 else "👎"
            outputs = run["outputs"]
            print(
                f"  {mark} [{outputs.get('intent', '?')}/{outputs.get('tone', '?')}] "
                f'"{run["inputs"].get("transcript", "")[:80]}"'
            )
            if outputs.get("response_text"):
                print(f'     → "{outputs["response_text"][:80]}"')
            comment = human.get("comment") or ""
            if comment and comment != AWAITING_REVIEW_COMMENT:
                print(f"     📝 {comment}")
            print()

    if show_suggestions:
        print("\n--- Improvement Suggestions ---\n")
        for suggestion in generate_suggestions(analysis):
            print(f"  {suggestion}")
        print()

    print("=" * 60)


def main(argv: list[str] | None = None) -> None:
    """Fetch the runs, print the report and optionally export it."""
    load_env_files()
    parser = argparse.ArgumentParser(description="Review LangSmith feedback for Karen Whisperer")
    parser.add_argument("--project", default=project_name(), help="LangSmith project (default: LANGSMITH_PROJECT)")
    parser.add_argument("--limit", type=int, default=200, help="Max runs to fetch")
    parser.add_argument("--failures-only", action="store_true", help="Only show negatively-rated interactions")
    parser.add_argument("--suggest", action="store_true", help="Generate improvement suggestions")
    parser.add_argument("--export", type=str, help="Export analysis to JSON file")
    args = parser.parse_args(argv)

    print(f"Fetching runs from LangSmith project '{args.project}'...")
    runs = fetch_runs(args.project, limit=args.limit)
    print(f"Found {len(runs)} live interaction runs.")

    analysis = analyze(runs, failures_only=args.failures_only)
    print_report(analysis, show_suggestions=args.suggest)

    if args.export:
        export_data = {
            "summary": {key: value for key, value in analysis.items() if key not in ("display_runs", "bad_runs")},
            "runs": analysis["display_runs"],
        }
        Path(args.export).write_text(json.dumps(export_data, indent=2, default=str), encoding="utf-8")
        print(f"Exported to {args.export}")


if __name__ == "__main__":
    main()
