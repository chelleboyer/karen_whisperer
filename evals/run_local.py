"""Run the rule-based policy pipeline over the classifier scenarios. Offline and deterministic.

Usage:
    .venv\\Scripts\\python.exe evals\\run_local.py                    # writes evals/results.json
    .venv\\Scripts\\python.exe evals\\run_local.py --write-baseline   # after a deliberate classifier change

Exits 1 when a threshold in the "classifier" section of evals/thresholds.json is missed.
"""

import sys
import json
import argparse
from pathlib import Path

from karen_whisperer.evaluation.report import check_thresholds
from karen_whisperer.evaluation.datasets import EVALS_DIR, load_thresholds, load_classifier_scenarios
from karen_whisperer.evaluation.classifier_eval import evaluate_scenarios


BASELINE_FILE = EVALS_DIR / "baseline_results.json"


def main(argv: list[str] | None = None) -> int:
    """Evaluate the scenarios, write the results and return the process exit code."""
    parser = argparse.ArgumentParser(description="Run the Karen Whisperer classifier and policy evaluation.")
    parser.add_argument("--scenarios", type=Path, default=EVALS_DIR / "scenarios.json", help="Scenario file to run.")
    parser.add_argument("--output", type=Path, default=EVALS_DIR / "results.json", help="Where to write the results.")
    parser.add_argument(
        "--write-baseline",
        action="store_true",
        help=f"Also overwrite {BASELINE_FILE.name}, which tests/test_migration_baseline.py pins. Say so when you do.",
    )
    args = parser.parse_args(argv)

    result = evaluate_scenarios(load_classifier_scenarios(args.scenarios))
    text = json.dumps(result, indent=2) + "\n"
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(text, encoding="utf-8")

    print(f"{len(result['details'])} scenarios")
    for name, metrics in [("all", result["metrics"]), *result.get("metrics_by_split", {}).items()]:
        print(f"  [{name}]")
        for metric, value in metrics.items():
            print(f"    {metric}: {'n/a' if value is None else format(value, '.3f')}")
    print(f"Details written to {args.output}")
    if args.write_baseline:
        BASELINE_FILE.write_text(text, encoding="utf-8")
        print(f"Baseline rewritten: {BASELINE_FILE}")

    misses = check_thresholds(result["metrics"], load_thresholds("classifier"))
    for miss in misses:
        print(f"THRESHOLD MISSED  {miss}")
    return 1 if misses else 0


if __name__ == "__main__":
    sys.exit(main())
