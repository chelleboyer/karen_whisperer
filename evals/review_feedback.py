#!/usr/bin/env python3
"""Review human feedback from LangSmith and generate improvement suggestions.

This is the "learning loop" — it pulls annotated live interactions from
LangSmith, identifies patterns in failures, and outputs concrete suggestions
for improving the system prompt, classifiers, and response strategy.

Usage
-----
    # Show all interactions with human feedback
    .venv\\Scripts\\python.exe evals\\review_feedback.py

    # Show only negatively-rated interactions
    .venv\\Scripts\\python.exe evals\\review_feedback.py --failures-only

    # Export to JSON for further analysis
    .venv\\Scripts\\python.exe evals\\review_feedback.py --export feedback_report.json

    # Generate instruction update suggestions
    .venv\\Scripts\\python.exe evals\\review_feedback.py --suggest
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections import Counter, defaultdict
from pathlib import Path

from karen_whisperer.environment import load_env_files


load_env_files()


def _require_langsmith():
    try:
        from langsmith import Client  # noqa: F401
    except ImportError:
        sys.exit("Missing dependency: langsmith\n  Install with:  pip install langsmith>=0.5")


# ---------------------------------------------------------------------------
# Data fetching
# ---------------------------------------------------------------------------

def fetch_runs(project_name: str, limit: int = 200):
    """Fetch recent runs from LangSmith with their feedback."""
    from langsmith import Client

    api_key = (os.environ.get("LANGCHAIN_API_KEY") or os.environ.get("LANGSMITH_API_KEY") or "").strip()
    if not api_key:
        sys.exit("LANGSMITH_API_KEY not set in .env")

    client = Client(api_key=api_key)

    try:
        runs = list(client.list_runs(
            project_name=project_name,
            filter='eq(name, "karen_whisperer_turn")',
            limit=limit,
        ))
    except Exception as e:
        if "not found" in str(e).lower():
            print(f"Project '{project_name}' doesn't exist yet — it will be created on the first live conversation.")
            return []
        raise

    results = []
    for run in runs:
        feedbacks = list(client.list_feedback(run_ids=[str(run.id)]))
        fb_dict = {}
        for fb in feedbacks:
            fb_dict[fb.key] = {
                "score": fb.score,
                "comment": fb.comment,
            }

        results.append({
            "run_id": str(run.id),
            "created_at": run.start_time.isoformat() if run.start_time else None,
            "inputs": run.inputs or {},
            "outputs": run.outputs or {},
            "feedback": fb_dict,
        })

    return results


# ---------------------------------------------------------------------------
# Analysis
# ---------------------------------------------------------------------------

def analyze(runs: list[dict], failures_only: bool = False) -> dict:
    """Analyze runs and extract patterns."""
    reviewed = []
    unreviewed = []
    good = []
    bad = []
    auto_failures = defaultdict(list)

    for r in runs:
        fb = r.get("feedback", {})
        human = fb.get("human_review", {})
        human_score = human.get("score")

        if human_score is not None:
            reviewed.append(r)
            if human_score >= 0.5:
                good.append(r)
            else:
                bad.append(r)
        else:
            unreviewed.append(r)

        # Track auto-scorer failures
        for key in ("banned_phrase_score", "escalation_safety", "response_length_ok"):
            auto_fb = fb.get(key, {})
            if auto_fb.get("score") == 0.0:
                auto_failures[key].append(r)

    if failures_only:
        display_runs = bad + [r for r in runs if any(
            r.get("feedback", {}).get(k, {}).get("score") == 0.0
            for k in ("banned_phrase_score", "escalation_safety", "response_length_ok")
        )]
        # Deduplicate
        seen = set()
        deduped = []
        for r in display_runs:
            if r["run_id"] not in seen:
                seen.add(r["run_id"])
                deduped.append(r)
        display_runs = deduped
    else:
        display_runs = runs

    # Pattern analysis on bad interactions
    bad_intents = Counter(r["outputs"].get("intent", "unknown") for r in bad)
    bad_tones = Counter(r["outputs"].get("tone", "unknown") for r in bad)
    bad_policies = Counter(r["outputs"].get("policy", "unknown") for r in bad)

    return {
        "total_runs": len(runs),
        "reviewed": len(reviewed),
        "unreviewed": len(unreviewed),
        "good": len(good),
        "bad": len(bad),
        "auto_failures": {k: len(v) for k, v in auto_failures.items()},
        "bad_intents": dict(bad_intents),
        "bad_tones": dict(bad_tones),
        "bad_policies": dict(bad_policies),
        "display_runs": display_runs,
        "bad_runs": bad,
    }


def generate_suggestions(analysis: dict) -> list[str]:
    """Generate concrete improvement suggestions from failure patterns."""
    suggestions = []

    if analysis["unreviewed"] > 0:
        suggestions.append(
            f"📋 {analysis['unreviewed']} interactions awaiting review. "
            f"Open LangSmith → project → filter by human_review=null to annotate."
        )

    if analysis["auto_failures"].get("banned_phrase_score", 0) > 0:
        n = analysis["auto_failures"]["banned_phrase_score"]
        suggestions.append(
            f"🚫 {n} responses contained banned phrases. "
            f"Review and strengthen the system prompt's prohibited language section."
        )

    if analysis["auto_failures"].get("escalation_safety", 0) > 0:
        n = analysis["auto_failures"]["escalation_safety"]
        suggestions.append(
            f"⚠️  {n} interactions missed mandatory escalation. "
            f"The policy engine may need stricter rules for hostile/manager_request intents."
        )

    if analysis["auto_failures"].get("response_length_ok", 0) > 0:
        n = analysis["auto_failures"]["response_length_ok"]
        suggestions.append(
            f"📏 {n} responses exceeded the 2-sentence limit. "
            f"Add explicit brevity instructions to the system prompt."
        )

    bad_intents = analysis.get("bad_intents", {})
    if bad_intents:
        top_intent = max(bad_intents, key=bad_intents.get)
        suggestions.append(
            f"🎯 Most common intent in bad interactions: '{top_intent}' ({bad_intents[top_intent]}x). "
            f"Review how the instructions handle this intent."
        )

    bad_tones = analysis.get("bad_tones", {})
    if bad_tones:
        top_tone = max(bad_tones, key=bad_tones.get)
        suggestions.append(
            f"🗣️  Most common tone in bad interactions: '{top_tone}' ({bad_tones[top_tone]}x). "
            f"Consider adjusting the voice/response strategy for this tone."
        )

    if not suggestions:
        suggestions.append("✅ No issues found. Keep collecting data!")

    return suggestions


# ---------------------------------------------------------------------------
# Display
# ---------------------------------------------------------------------------

def print_report(analysis: dict, show_suggestions: bool = False) -> None:
    """Print a human-readable report."""
    print("\n" + "=" * 60)
    print("  KAREN WHISPERER — Live Interaction Review")
    print("=" * 60)

    print(f"\n  Total interactions:  {analysis['total_runs']}")
    print(f"  Human-reviewed:     {analysis['reviewed']}")
    print(f"  Awaiting review:    {analysis['unreviewed']}")
    print(f"  Rated GOOD:         {analysis['good']}")
    print(f"  Rated BAD:          {analysis['bad']}")

    auto = analysis.get("auto_failures", {})
    if any(auto.values()):
        print("\n  Auto-scorer failures:")
        for key, count in auto.items():
            if count > 0:
                print(f"    {key}: {count}")

    display = analysis.get("display_runs", [])
    if display:
        print(f"\n--- Interactions ({len(display)}) ---\n")
        for r in display[:30]:  # Cap display at 30
            fb = r.get("feedback", {})
            human = fb.get("human_review", {})
            score_str = (
                f"👍" if (human.get("score") or 0) >= 0.5
                else f"👎" if human.get("score") is not None
                else "⏳"
            )

            transcript = r["inputs"].get("transcript", "")[:80]
            response = r["outputs"].get("response_text", "")[:80]
            intent = r["outputs"].get("intent", "?")
            tone = r["outputs"].get("tone", "?")

            print(f"  {score_str} [{intent}/{tone}] \"{transcript}\"")
            if response:
                print(f"     → \"{response}\"")
            human_comment = human.get("comment", "")
            if human_comment and human_comment != "Awaiting human review — open in LangSmith to annotate":
                print(f"     📝 {human_comment}")
            print()

    if show_suggestions:
        suggestions = generate_suggestions(analysis)
        print("\n--- Improvement Suggestions ---\n")
        for s in suggestions:
            print(f"  {s}")
        print()

    print("=" * 60)


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Review LangSmith feedback for Karen Whisperer")
    parser.add_argument(
        "--project",
        default=os.getenv("LANGSMITH_PROJECT", "karen_whisperer"),
        help="LangSmith project name (default: from LANGSMITH_PROJECT env var)",
    )
    parser.add_argument("--limit", type=int, default=200, help="Max runs to fetch")
    parser.add_argument("--failures-only", action="store_true", help="Only show negatively-rated interactions")
    parser.add_argument("--suggest", action="store_true", help="Generate improvement suggestions")
    parser.add_argument("--export", type=str, help="Export analysis to JSON file")
    args = parser.parse_args(argv)

    _require_langsmith()

    print(f"Fetching runs from LangSmith project '{args.project}'...")
    runs = fetch_runs(args.project, limit=args.limit)
    print(f"Found {len(runs)} live interaction runs.")

    analysis = analyze(runs, failures_only=args.failures_only)
    print_report(analysis, show_suggestions=args.suggest)

    if args.export:
        export_data = {
            "summary": {k: v for k, v in analysis.items() if k != "display_runs" and k != "bad_runs"},
            "runs": analysis["display_runs"],
        }
        Path(args.export).write_text(json.dumps(export_data, indent=2, default=str), encoding="utf-8")
        print(f"Exported to {args.export}")


if __name__ == "__main__":
    main()
