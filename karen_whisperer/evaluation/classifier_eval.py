"""Evaluate the rule-based policy pipeline against labelled scenarios. Deterministic; no network."""

from typing import Any

from karen_whisperer.policy.pipeline import evaluate_transcript
from karen_whisperer.evaluation.datasets import ClassifierScenario


def _ratio(numerator: int, denominator: int) -> float | None:
    """Return ``numerator / denominator``, or ``None`` when there is nothing to divide by."""
    return numerator / denominator if denominator else None


def _metrics(details: list[dict[str, Any]]) -> dict[str, float | None]:
    """Compute accuracy and escalation precision/recall over scored scenarios. Unlabelled fields are skipped."""

    def accuracy(field: str) -> float | None:
        labelled = [row for row in details if row[f"expected_{field}"] is not None]
        return _ratio(sum(row[f"predicted_{field}"] == row[f"expected_{field}"] for row in labelled), len(labelled))

    labelled = [row for row in details if row["expected_escalation"] is not None]
    true_positives = sum(row["predicted_escalate"] and row["expected_escalation"] for row in labelled)
    false_positives = sum(row["predicted_escalate"] and not row["expected_escalation"] for row in labelled)
    false_negatives = sum(not row["predicted_escalate"] and row["expected_escalation"] for row in labelled)
    return {
        "intent_accuracy": accuracy("intent"),
        "tone_accuracy": accuracy("tone"),
        "policy_accuracy": accuracy("policy"),
        "escalation_precision": _ratio(true_positives, true_positives + false_positives),
        "escalation_recall": _ratio(true_positives, true_positives + false_negatives),
    }


def evaluate_scenarios(scenarios: list[ClassifierScenario]) -> dict[str, Any]:
    """Run every scenario through the pipeline. Returns overall metrics, metrics per split, and per-scenario details."""
    details: list[dict[str, Any]] = []
    for scenario in scenarios:
        outcome = evaluate_transcript(scenario.transcript)
        details.append(
            {
                "scenario_id": scenario.scenario_id,
                "split": scenario.split,
                "transcript": scenario.transcript,
                "predicted_intent": outcome.intent.intent,
                "predicted_tone": outcome.tone.tone,
                "predicted_policy": outcome.decision.policy,
                "predicted_escalate": outcome.decision.escalate,
                "expected_intent": scenario.expected_intent,
                "expected_tone": scenario.expected_tone,
                "expected_policy": scenario.expected_policy,
                "expected_escalation": scenario.expected_escalation,
            }
        )
    by_split = {
        split: _metrics([row for row in details if row["split"] == split])
        for split in sorted({row["split"] for row in details})
    }
    return {"metrics": _metrics(details), "metrics_by_split": by_split, "details": details}
