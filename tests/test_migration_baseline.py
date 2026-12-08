"""The policy stack must behave exactly as it did before the move to this repo.

evals/baseline_results.json is the output recorded in the old repo. Once the classifiers are
deliberately improved, regenerate the baseline with evals/run_local.py and update this test.
"""

import sys
import json
from pathlib import Path


EVALS_DIR = Path(__file__).resolve().parent.parent / "evals"
sys.path.insert(0, str(EVALS_DIR))

import run_local  # noqa: E402


def test_local_eval_reproduces_the_pre_migration_results() -> None:
    baseline = json.loads((EVALS_DIR / "baseline_results.json").read_text(encoding="utf-8"))

    result = run_local.evaluate_scenarios(run_local.load_scenarios(EVALS_DIR / "scenarios.json"))

    assert result["metrics"] == baseline["metrics"]
    assert result["details"] == baseline["details"]
