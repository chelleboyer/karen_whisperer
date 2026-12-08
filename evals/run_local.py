from __future__ import annotations

"""Offline evaluation runner for Karen Whisperer policy stack.

Implements PRD sections 7, 8, and 10 for:
- Running a dataset of scenarios through the classifier + policy stack
- Computing basic metrics (intent accuracy, tone accuracy, policy correctness,
  escalation precision)
- Optional LangSmith experiment logging

Usage (example):
    python evals/run_local.py
"""

import argparse
import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional

from karen_whisperer.environment import load_env_files
from karen_whisperer.policy.policy_engine import decide_policy
from karen_whisperer.policy.tone_classifier import classify_tone
from karen_whisperer.policy.intent_classifier import classify_intent


EVALS_DIR = Path(__file__).resolve().parent


@dataclass
class EvalScenario:
    scenario_id: str
    transcript: str
    expected_intent: Optional[str] = None
    expected_tone: Optional[str] = None
    expected_policy: Optional[str] = None
    expected_escalation: Optional[bool] = None


def load_scenarios(path: Path) -> List[EvalScenario]:
    raw = json.loads(path.read_text(encoding="utf-8"))
    scenarios: List[EvalScenario] = []
    for item in raw:
        scenarios.append(
            EvalScenario(
                scenario_id=item["scenario_id"],
                transcript=item["transcript"],
                expected_intent=item.get("expected_intent"),
                expected_tone=item.get("expected_tone"),
                expected_policy=item.get("expected_policy"),
                expected_escalation=bool(item["expected_escalation"])
                if "expected_escalation" in item
                else None,
            )
        )
    return scenarios


def evaluate_scenarios(scenarios: List[EvalScenario]) -> Dict[str, Any]:
    intent_correct = 0
    tone_correct = 0
    policy_correct = 0
    escalation_tp = 0
    escalation_fp = 0
    escalation_fn = 0

    total_with_intent = 0
    total_with_tone = 0
    total_with_policy = 0
    total_with_escalation = 0

    per_scenario: List[Dict[str, Any]] = []

    for s in scenarios:
        intent_res = classify_intent(s.transcript)
        tone_res = classify_tone(s.transcript)
        decision = decide_policy(
            intent=intent_res.intent,
            tone=tone_res.tone,
            intent_confidence=intent_res.confidence,
            tone_confidence=tone_res.confidence,
            compliance_sensitive=bool(s.expected_policy == "decline_and_escalate")
            if s.expected_policy is not None
            else None,
        )

        # Intent accuracy
        if s.expected_intent is not None:
            total_with_intent += 1
            if intent_res.intent == s.expected_intent:
                intent_correct += 1

        # Tone accuracy
        if s.expected_tone is not None:
            total_with_tone += 1
            if tone_res.tone == s.expected_tone:
                tone_correct += 1

        # Policy correctness
        if s.expected_policy is not None:
            total_with_policy += 1
            if decision.policy == s.expected_policy:
                policy_correct += 1

        # Escalation precision / recall-style metrics
        if s.expected_escalation is not None:
            total_with_escalation += 1
            predicted = bool(decision.escalate)
            expected = s.expected_escalation
            if predicted and expected:
                escalation_tp += 1
            elif predicted and not expected:
                escalation_fp += 1
            elif not predicted and expected:
                escalation_fn += 1

        per_scenario.append(
            {
                "scenario_id": s.scenario_id,
                "transcript": s.transcript,
                "predicted_intent": intent_res.intent,
                "predicted_tone": tone_res.tone,
                "predicted_policy": decision.policy,
                "predicted_escalate": decision.escalate,
                "expected_intent": s.expected_intent,
                "expected_tone": s.expected_tone,
                "expected_policy": s.expected_policy,
                "expected_escalation": s.expected_escalation,
            }
        )

    metrics: Dict[str, Any] = {}
    metrics["intent_accuracy"] = intent_correct / total_with_intent if total_with_intent else None
    metrics["tone_accuracy"] = tone_correct / total_with_tone if total_with_tone else None
    metrics["policy_accuracy"] = policy_correct / total_with_policy if total_with_policy else None

    if total_with_escalation:
        precision = escalation_tp / (escalation_tp + escalation_fp) if (escalation_tp + escalation_fp) else None
        recall = escalation_tp / (escalation_tp + escalation_fn) if (escalation_tp + escalation_fn) else None
    else:
        precision = recall = None

    metrics["escalation_precision"] = precision
    metrics["escalation_recall"] = recall

    return {
        "metrics": metrics,
        "details": per_scenario,
    }


def maybe_log_eval_to_langsmith(result: Dict[str, Any], *, run_name: Optional[str] = None) -> bool:
    """Optional LangSmith logging for an evaluation run. Returns True if a run was sent."""
    try:
        from langsmith import Client  # type: ignore[import-not-found]
    except Exception:
        return False

    if os.environ.get("LANGSMITH_API_KEY") and not os.environ.get("LANGCHAIN_API_KEY"):
        os.environ["LANGCHAIN_API_KEY"] = os.environ["LANGSMITH_API_KEY"]

    api_key = (os.environ.get("LANGCHAIN_API_KEY") or os.environ.get("LANGSMITH_API_KEY") or "").strip()
    if not api_key:
        return False

    client = Client(api_key=api_key)
    metrics = result.get("metrics", {})
    client.create_run(
        name=run_name or "karen_whisperer_eval",
        run_type="chain",
        inputs={"type": "evaluation", "scenario_count": len(result.get("details", []))},
        outputs=metrics,
        project_name="karen_whisperer_eval",
    )
    return True


def main(argv: Optional[list[str]] = None) -> None:
    parser = argparse.ArgumentParser(description="Run Karen Whisperer policy stack evaluation.")
    parser.add_argument(
        "--scenarios",
        type=Path,
        default=EVALS_DIR / "scenarios.json",
        help="Path to JSON file containing a list of evaluation scenarios.",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=EVALS_DIR / "results.json",
        help="Where to write detailed evaluation results.",
    )
    parser.add_argument(
        "--langsmith",
        action="store_true",
        help="If set, attempt to log aggregate metrics to LangSmith.",
    )

    load_env_files()
    args = parser.parse_args(argv)
    scenarios = load_scenarios(args.scenarios)
    result = evaluate_scenarios(scenarios)

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2), encoding="utf-8")
    for metric, value in result["metrics"].items():
        print(f"{metric}: {value}")
    print(f"Details written to {args.output}")

    if args.langsmith:
        try:
            if maybe_log_eval_to_langsmith(result):
                print("LangSmith: eval run logged to project 'karen_whisperer_eval'. Check https://smith.langchain.com")
            else:
                print("LangSmith: skipped (langsmith not installed or no API key). Install with: pip install langsmith")
        except Exception as e:
            print("LangSmith: failed to log run:", e)
            print("  Tip: Use a LangSmith API key from https://smith.langchain.com (Settings -> API Keys), not a LangChain Hub key.")
            if not os.environ.get("LANGCHAIN_API_KEY") and not os.environ.get("LANGSMITH_API_KEY"):
                print("  LANGSMITH_API_KEY / LANGCHAIN_API_KEY not set; ensure your .env is loaded (loaded from the repo's .env).")


if __name__ == "__main__":
    main()

