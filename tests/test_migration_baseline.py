"""The policy pipeline must keep producing the pinned results until it is changed on purpose.

evals/baseline_results.json was regenerated deliberately on 2026-12-08, after the classifiers moved to
word-boundary matching and the scenarios grew from 10 to 52 with a dev/holdout split. Before that it held
the output recorded in the old repo. When you change the classifiers or the scenarios on purpose, regenerate
it with ``evals/run_local.py --write-baseline`` and report the old and new numbers.
"""

import json

from karen_whisperer.evaluation.datasets import EVALS_DIR, load_classifier_scenarios
from karen_whisperer.evaluation.classifier_eval import evaluate_scenarios


def test_local_eval_reproduces_the_pinned_baseline() -> None:
    baseline = json.loads((EVALS_DIR / "baseline_results.json").read_text(encoding="utf-8"))

    result = evaluate_scenarios(load_classifier_scenarios())

    assert result == baseline
