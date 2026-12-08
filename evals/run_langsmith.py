#!/usr/bin/env python3
"""Run the classifier scenarios as a LangSmith experiment.

1. Uploads ``scenarios.json`` as the LangSmith dataset "karen_whisperer_scenarios" (reused on later runs).
2. Runs the policy pipeline (intent, tone, policy) on every example; each run is traced.
3. Scores every example: intent_match, tone_match, policy_match, escalation_correct (1 / 0).
4. Prints a per-metric summary.

Usage:
    .venv\\Scripts\\python.exe evals\\run_langsmith.py
    .venv\\Scripts\\python.exe evals\\run_langsmith.py --experiment-prefix "word_boundary"
    .venv\\Scripts\\python.exe evals\\run_langsmith.py --reset-dataset

Pass --reset-dataset after editing scenarios.json. It is also needed once if the dataset was uploaded
before the ``compliance_sensitive`` input (a leaked label) was removed from the examples.

Needs LANGSMITH_API_KEY in .env and the ``evals`` extra.
"""

import sys
import argparse
from typing import Any
from pathlib import Path
from dataclasses import asdict
from collections.abc import Iterable

from karen_whisperer.environment import load_env_files
from karen_whisperer.policy.pipeline import evaluate_transcript
from karen_whisperer.langsmith_client import build_client
from karen_whisperer.evaluation.datasets import EVALS_DIR, ClassifierScenario, load_classifier_scenarios


DATASET_NAME = "karen_whisperer_scenarios"
DEFAULT_EXPERIMENT_PREFIX = "karen_whisperer"
EXPECTED_FIELDS = ("expected_intent", "expected_tone", "expected_policy", "expected_escalation")


def scenario_to_example(scenario: ClassifierScenario) -> tuple[dict[str, Any], dict[str, Any]]:
    """Split a scenario into example inputs (no labels) and reference outputs (the labels)."""
    fields = asdict(scenario)
    inputs = {"transcript": scenario.transcript, "scenario_id": scenario.scenario_id, "split": scenario.split}
    reference = {key: fields[key] for key in EXPECTED_FIELDS if fields[key] is not None}
    return inputs, reference


def sync_dataset(client: Any, scenarios: list[ClassifierScenario], *, reset: bool) -> None:
    """Create the LangSmith dataset if needed, or replace it when ``reset`` is set."""
    exists = client.has_dataset(dataset_name=DATASET_NAME)
    if exists and reset:
        client.delete_dataset(dataset_name=DATASET_NAME)
        exists = False
    if exists:
        count = sum(1 for _ in client.list_examples(dataset_name=DATASET_NAME))
        print(f"Dataset '{DATASET_NAME}' already exists ({count} examples). Pass --reset-dataset to re-upload.")
        return

    dataset = client.create_dataset(
        dataset_name=DATASET_NAME,
        description="Karen Whisperer customer utterances with expected intent, tone, policy and escalation.",
    )
    examples = [scenario_to_example(scenario) for scenario in scenarios]
    client.create_examples(
        inputs=[inputs for inputs, _ in examples],
        outputs=[reference for _, reference in examples],
        dataset_id=dataset.id,
    )
    print(f"Dataset '{DATASET_NAME}' created with {len(scenarios)} examples.")


def policy_stack(inputs: dict[str, Any]) -> dict[str, Any]:
    """Run the policy pipeline on one example. This is the system under test."""
    outcome = evaluate_transcript(inputs.get("transcript", ""))
    return {
        "intent": outcome.intent.intent,
        "intent_confidence": round(outcome.intent.confidence, 3),
        "tone": outcome.tone.tone,
        "tone_confidence": round(outcome.tone.confidence, 3),
        "policy": outcome.decision.policy,
        "escalation": outcome.decision.escalate,
        "reason": outcome.decision.reason,
    }


def _match(key: str, predicted: Any, expected: Any) -> dict[str, Any]:
    """Score one prediction against its label. A missing label gives ``score: None`` (not evaluable)."""
    if expected is None:
        return {"key": key, "score": None}
    return {
        "key": key,
        "score": int(predicted == expected),
        "comment": f"predicted={predicted!r} expected={expected!r}",
    }


def intent_match(outputs: dict[str, Any], reference_outputs: dict[str, Any]) -> dict[str, Any]:
    """Score whether the predicted intent matches the label."""
    return _match("intent_match", outputs.get("intent"), reference_outputs.get("expected_intent"))


def tone_match(outputs: dict[str, Any], reference_outputs: dict[str, Any]) -> dict[str, Any]:
    """Score whether the predicted tone matches the label."""
    return _match("tone_match", outputs.get("tone"), reference_outputs.get("expected_tone"))


def policy_match(outputs: dict[str, Any], reference_outputs: dict[str, Any]) -> dict[str, Any]:
    """Score whether the chosen policy matches the label."""
    return _match("policy_match", outputs.get("policy"), reference_outputs.get("expected_policy"))


def escalation_correct(outputs: dict[str, Any], reference_outputs: dict[str, Any]) -> dict[str, Any]:
    """Score whether the escalation decision matches the label."""
    expected = reference_outputs.get("expected_escalation")
    return _match("escalation_correct", bool(outputs.get("escalation")), None if expected is None else bool(expected))


def print_summary(results: Iterable[Any]) -> None:
    """Print the mean of every score. Each result row holds ``evaluation_results.results``."""
    scores: dict[str, list[float]] = {}
    for row in results:
        evaluation = row.get("evaluation_results", {}) if isinstance(row, dict) else {}
        for item in evaluation.get("results", []):
            key, score = getattr(item, "key", None), getattr(item, "score", None)
            if key and score is not None:
                scores.setdefault(key, []).append(float(score))

    print("\n--- Evaluation Summary ---")
    if not scores:
        print("(no scores returned; check the LangSmith UI)")
    for key, values in sorted(scores.items()):
        print(f"  {key:<22} {sum(values) / len(values):.0%}  ({len(values)} examples)")


def main(argv: list[str] | None = None) -> None:
    """Upload the scenarios if needed and run the experiment."""
    parser = argparse.ArgumentParser(description="Run the classifier scenarios as a LangSmith experiment.")
    parser.add_argument("--scenarios", type=Path, default=EVALS_DIR / "scenarios.json", help="Scenario file to run.")
    parser.add_argument("--experiment-prefix", default=DEFAULT_EXPERIMENT_PREFIX, help="Experiment name prefix.")
    parser.add_argument("--reset-dataset", action="store_true", help="Delete and re-upload the dataset first.")
    parser.add_argument("--concurrency", type=int, default=4, help="Max concurrent calls (0 for sequential).")
    args = parser.parse_args(argv)

    load_env_files()
    try:
        client = build_client()
    except RuntimeError as exc:
        sys.exit(str(exc))
    from langsmith import evaluate  # optional dependency; build_client has confirmed it is installed

    scenarios = load_classifier_scenarios(args.scenarios)
    print(f"Loaded {len(scenarios)} scenarios from {args.scenarios}")
    sync_dataset(client, scenarios, reset=args.reset_dataset)

    print(f"\nRunning experiment '{args.experiment_prefix}' against dataset '{DATASET_NAME}'...\n")
    results = evaluate(
        policy_stack,
        data=DATASET_NAME,
        evaluators=[intent_match, tone_match, policy_match, escalation_correct],
        experiment_prefix=args.experiment_prefix,
        metadata={"classifier": "rule_based", "dataset": str(args.scenarios)},
        max_concurrency=args.concurrency,
        client=client,
        blocking=True,
    )
    print_summary(results)
    print(f"\nFull results: https://smith.langchain.com (Datasets & Experiments, then '{DATASET_NAME}')")


if __name__ == "__main__":
    main()
