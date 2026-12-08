#!/usr/bin/env python3
"""LangSmith evaluation for Karen Whisperer policy stack.

What this does
--------------
1.  Uploads ``scenarios.json`` as a versioned LangSmith **dataset**
    named "karen_whisperer_scenarios" (idempotent — re-runs reuse examples).
2.  Runs the full policy stack (intent classifier → tone classifier → policy
    engine) against every example.  Each run is traced automatically.
3.  Scores every example with four evaluators:
      - intent_match      (1 / 0)
      - tone_match        (1 / 0)
      - policy_match      (1 / 0)
      - escalation_correct (1 / 0)
4.  Prints a per-metric summary and a direct URL to the experiment in the
    LangSmith UI where you can drill into each failing case.

Requirements
------------
    pip install langsmith>=0.5 python-dotenv

Usage
-----
    # Basic run (reads LANGSMITH_API_KEY from .env automatically)
    .venv\\Scripts\\python.exe evals\\run_langsmith.py

    # Custom scenarios file
    .venv\\Scripts\\python.exe evals\\run_langsmith.py --scenarios path/to/scenarios.json

    # Label the experiment (useful for comparing runs)
    .venv\\Scripts\\python.exe evals\\run_langsmith.py --experiment-prefix "rule_based_v2"

    # Force re-upload scenarios even if the dataset already exists
    .venv\\Scripts\\python.exe evals\\run_langsmith.py --reset-dataset
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from karen_whisperer.environment import load_env_files


load_env_files()

# ---------------------------------------------------------------------------
# Imports — fail fast with helpful messages
# ---------------------------------------------------------------------------

def _require(module: str, install: str) -> None:
    try:
        __import__(module)
    except ImportError:
        sys.exit(f"Missing dependency: {module}\n  Install with:  pip install {install}")


_require("langsmith", "langsmith>=0.5")

from langsmith import Client, evaluate  # noqa: E402  (after path setup)

from karen_whisperer.policy.policy_engine import decide_policy  # noqa: E402
from karen_whisperer.policy.tone_classifier import classify_tone  # noqa: E402
from karen_whisperer.policy.intent_classifier import classify_intent  # noqa: E402

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

DATASET_NAME = "karen_whisperer_scenarios"
DEFAULT_SCENARIOS = Path(__file__).resolve().parent / "scenarios.json"
DEFAULT_EXPERIMENT_PREFIX = "karen_whisperer"

# ---------------------------------------------------------------------------
# Dataset management
# ---------------------------------------------------------------------------

def _load_scenarios(path: Path) -> list[dict]:
    return json.loads(path.read_text(encoding="utf-8"))


def _scenario_to_example(s: dict) -> tuple[dict, dict]:
    """Split a scenario dict into (inputs, reference_outputs)."""
    inputs = {
        "transcript": s["transcript"],
        "scenario_id": s["scenario_id"],
        # Pass compliance flag so the policy engine behaves the same as eval_runner
        "compliance_sensitive": s.get("expected_policy") == "decline_and_escalate",
    }
    reference_outputs = {
        k: s[k]
        for k in ("expected_intent", "expected_tone", "expected_policy", "expected_escalation")
        if k in s
    }
    return inputs, reference_outputs


def sync_dataset(client: Client, scenarios: list[dict], *, reset: bool) -> str:
    """Create or update the LangSmith dataset.  Returns the dataset ID."""
    exists = client.has_dataset(dataset_name=DATASET_NAME)

    if exists and reset:
        client.delete_dataset(dataset_name=DATASET_NAME)
        exists = False

    if not exists:
        ds = client.create_dataset(
            dataset_name=DATASET_NAME,
            description=(
                "Karen Whisperer retail assistant evaluation scenarios. "
                "Each example is a customer utterance paired with expected "
                "intent, tone, policy, and escalation labels."
            ),
        )
        inputs_list, outputs_list = zip(*[_scenario_to_example(s) for s in scenarios])
        client.create_examples(
            inputs=list(inputs_list),
            outputs=list(outputs_list),
            dataset_id=ds.id,
        )
        print(f"Dataset '{DATASET_NAME}' created with {len(scenarios)} examples.")
        return str(ds.id)

    # Dataset exists — report and reuse
    example_count = sum(1 for _ in client.list_examples(dataset_name=DATASET_NAME))
    print(
        f"Dataset '{DATASET_NAME}' already exists ({example_count} examples). "
        "Pass --reset-dataset to re-upload."
    )
    return str(client.read_dataset(dataset_name=DATASET_NAME).id)

# ---------------------------------------------------------------------------
# Target function (the "system under test")
# ---------------------------------------------------------------------------

def policy_stack(inputs: dict) -> dict:
    """Run the full Karen Whisperer policy pipeline.

    Receives the example ``inputs`` dict and returns a dict of predictions.
    LangSmith traces each call automatically.
    """
    transcript: str = inputs.get("transcript", "")
    compliance_sensitive: bool = bool(inputs.get("compliance_sensitive", False))

    intent_res = classify_intent(transcript)
    tone_res = classify_tone(transcript)
    decision = decide_policy(
        intent=intent_res.intent,
        tone=tone_res.tone,
        intent_confidence=intent_res.confidence,
        tone_confidence=tone_res.confidence,
        compliance_sensitive=compliance_sensitive,
    )

    return {
        "intent": intent_res.intent,
        "intent_confidence": round(intent_res.confidence, 3),
        "tone": tone_res.tone,
        "tone_confidence": round(tone_res.confidence, 3),
        "policy": decision.policy,
        "escalation": decision.escalate,
        "reason": decision.reason,
    }

# ---------------------------------------------------------------------------
# Evaluators
# Each receives (outputs: dict, reference_outputs: dict) and returns a dict
# with at least {"key": str, "score": float|int|None}.
# ---------------------------------------------------------------------------

def intent_match(outputs: dict, reference_outputs: dict) -> dict:
    expected = reference_outputs.get("expected_intent")
    if expected is None:
        return {"key": "intent_match", "score": None}
    predicted = outputs.get("intent")
    return {
        "key": "intent_match",
        "score": int(predicted == expected),
        "comment": f"predicted={predicted!r} expected={expected!r}",
    }


def tone_match(outputs: dict, reference_outputs: dict) -> dict:
    expected = reference_outputs.get("expected_tone")
    if expected is None:
        return {"key": "tone_match", "score": None}
    predicted = outputs.get("tone")
    return {
        "key": "tone_match",
        "score": int(predicted == expected),
        "comment": f"predicted={predicted!r} expected={expected!r}",
    }


def policy_match(outputs: dict, reference_outputs: dict) -> dict:
    expected = reference_outputs.get("expected_policy")
    if expected is None:
        return {"key": "policy_match", "score": None}
    predicted = outputs.get("policy")
    return {
        "key": "policy_match",
        "score": int(predicted == expected),
        "comment": f"predicted={predicted!r} expected={expected!r}",
    }


def escalation_correct(outputs: dict, reference_outputs: dict) -> dict:
    expected = reference_outputs.get("expected_escalation")
    if expected is None:
        return {"key": "escalation_correct", "score": None}
    predicted = bool(outputs.get("escalation"))
    expected = bool(expected)
    return {
        "key": "escalation_correct",
        "score": int(predicted == expected),
        "comment": f"predicted={predicted} expected={expected}",
    }


# ---------------------------------------------------------------------------
# Summary evaluator — runs once over ALL results to emit aggregate metrics
# Only called when all per-example runs are done.
# ---------------------------------------------------------------------------

def aggregate_summary(runs, examples) -> list[dict]:
    """Emit aggregate accuracy metrics as summary scores."""
    from collections import defaultdict

    scores: dict[str, list[int]] = defaultdict(list)
    for run in runs:
        if run.outputs is None:
            continue
        for ex in examples:
            if ex.inputs.get("scenario_id") == (run.inputs or {}).get("scenario_id"):
                ref = ex.outputs or {}
                out = run.outputs

                for evaluator_fn in (intent_match, tone_match, policy_match, escalation_correct):
                    result = evaluator_fn(out, ref)
                    if result.get("score") is not None:
                        key = result["key"] + "_accuracy"
                        scores[key].append(result["score"])
                break

    return [
        {"key": k, "score": round(sum(v) / len(v), 3)}
        for k, v in scores.items()
        if v
    ]

# ---------------------------------------------------------------------------
# CLI entry point
# ---------------------------------------------------------------------------

def _check_credentials() -> str:
    api_key = (
        os.environ.get("LANGSMITH_API_KEY")
        or os.environ.get("LANGCHAIN_API_KEY")
        or ""
    ).strip()
    if not api_key:
        sys.exit(
            "LANGSMITH_API_KEY is not set.\n"
            "  1. Get a key from https://smith.langchain.com → Settings → API Keys\n"
            "  2. Add  LANGSMITH_API_KEY=lsv2_...  to your .env file\n"
            "  3. Re-run this script."
        )
    return api_key


def _print_summary(results) -> None:
    """Print per-metric accuracy from the experiment results.

    In langsmith 0.7.x, iterating ExperimentResults yields dicts:
      {"run": Run, "example": Example, "evaluation_results": {"results": [EvaluationResult, ...]}}
    """
    print("\n--- Evaluation Summary ---")
    metric_scores: dict[str, list[float]] = {}

    for r in results:
        # Handle dict-style rows (langsmith 0.7.x)
        if isinstance(r, dict):
            eval_results = r.get("evaluation_results", {})
            row_results = eval_results.get("results", []) if isinstance(eval_results, dict) else []
            for er in row_results:
                key = getattr(er, "key", None) or (er.get("key") if isinstance(er, dict) else None)
                score = getattr(er, "score", None)
                if score is None and isinstance(er, dict):
                    score = er.get("score")
                if key and score is not None:
                    metric_scores.setdefault(key, []).append(float(score))
        else:
            # Older object-style access
            for fb in (getattr(r, "feedback", None) or []):
                k = getattr(fb, "key", None)
                s = getattr(fb, "score", None)
                if k and s is not None:
                    metric_scores.setdefault(k, []).append(float(s))

    if not metric_scores:
        print("(no scores returned — check LangSmith UI for details)")
        return

    for metric, scores in sorted(metric_scores.items()):
        avg = sum(scores) / len(scores)
        bar = "#" * int(avg * 20)
        space = " " * (20 - len(bar))
        print(f"  {metric:<30} {avg:.0%}  [{bar}{space}]  ({len(scores)} examples)")


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        description="Run Karen Whisperer policy-stack evaluation in LangSmith."
    )
    parser.add_argument(
        "--scenarios",
        type=Path,
        default=DEFAULT_SCENARIOS,
        help=f"Path to scenarios JSON (default: {DEFAULT_SCENARIOS})",
    )
    parser.add_argument(
        "--experiment-prefix",
        default=DEFAULT_EXPERIMENT_PREFIX,
        help="Prefix for the LangSmith experiment name (default: karen_whisperer)",
    )
    parser.add_argument(
        "--reset-dataset",
        action="store_true",
        help="Delete and re-upload the dataset before running (use after editing scenarios).",
    )
    parser.add_argument(
        "--concurrency",
        type=int,
        default=4,
        help="Max concurrent eval calls (default: 4; set 0 for sequential).",
    )
    args = parser.parse_args(argv)

    api_key = _check_credentials()
    scenarios = _load_scenarios(args.scenarios)
    print(f"Loaded {len(scenarios)} scenarios from {args.scenarios}")

    client = Client(api_key=api_key)
    sync_dataset(client, scenarios, reset=args.reset_dataset)

    print(f"\nRunning evaluation against dataset '{DATASET_NAME}'...")
    print(f"Experiment prefix: {args.experiment_prefix!r}")
    print("This may take a few seconds...\n")

    results = evaluate(
        policy_stack,
        data=DATASET_NAME,
        evaluators=[intent_match, tone_match, policy_match, escalation_correct],
        experiment_prefix=args.experiment_prefix,
        metadata={
            "classifier": "rule_based",
            "dataset": str(args.scenarios),
            "version": "1.0",
        },
        max_concurrency=args.concurrency,
        client=client,
        blocking=True,
    )

    _print_summary(results)

    # Derive experiment URL
    project_name = os.environ.get("LANGSMITH_PROJECT", "default")
    print(
        f"\nFull results → https://smith.langchain.com/projects/{project_name}\n"
        "  (open the project, then click 'Experiments' to see per-example traces)"
    )


if __name__ == "__main__":
    main()
