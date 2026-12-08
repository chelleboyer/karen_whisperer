#!/usr/bin/env python3
"""Groundedness: does the spoken answer state only what the tools returned (deterministic checks plus the optional Claude judge).

Drives the real hosted voice backend with typed text; no robot is needed. Retail backend calls are
scripted from the dataset, and the signal tools run for real in a throwaway data directory with Slack unset.

Usage:
    .venv\\Scripts\\python.exe evals\run_groundedness.py
    .venv\\Scripts\\python.exe evals\run_groundedness.py --only <case id> --repeat 3

Needs `hf auth login` or HF_TOKEN. Writes evals/results/groundedness-latest.json.
Exit code: 0 thresholds met, 1 a threshold in evals/thresholds.json missed, 2 the eval could not run.
"""

import sys

from karen_whisperer.evaluation import prepare_environment


prepare_environment()

from karen_whisperer.evaluation import live_suite  # noqa: E402


if __name__ == "__main__":
    sys.exit(live_suite.main("groundedness"))
