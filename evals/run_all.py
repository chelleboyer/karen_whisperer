#!/usr/bin/env python3
"""Run every live eval in order: retrieval, tool selection, agentic, groundedness.

Usage:
    .venv\\Scripts\\python.exe evals\\run_all.py
    .venv\\Scripts\\python.exe evals\\run_all.py --repeat 3 --no-judge

Each suite runs as its own process and writes its own report under evals/results/. The exit code is
the worst of the four: 0 all thresholds met, 1 a threshold missed, 2 a suite could not run.
"""

import sys
import argparse
import subprocess
from pathlib import Path


EVALS_DIR = Path(__file__).resolve().parent
LIVE_SUITES = ("tool_selection", "agentic", "groundedness")


def main(argv: list[str] | None = None) -> int:
    """Run the four suites and return the worst exit code."""
    parser = argparse.ArgumentParser(description="Run every live eval suite.")
    parser.add_argument("--repeat", type=int, default=1, help="Run every model case this many times (default 1).")
    parser.add_argument("--no-judge", action="store_true", help="Skip the Claude judge in the groundedness suite.")
    parser.add_argument("--pause", type=float, metavar="SECONDS", help="Wait between cases (see the suite runners).")
    args = parser.parse_args(argv)

    codes: dict[str, int] = {}
    codes["retrieval"] = subprocess.run([sys.executable, str(EVALS_DIR / "run_retrieval.py")]).returncode
    for suite in LIVE_SUITES:
        command = [sys.executable, str(EVALS_DIR / f"run_{suite}.py"), "--repeat", str(args.repeat)]
        if args.pause is not None:
            command += ["--pause", str(args.pause)]
        if args.no_judge and suite == "groundedness":
            command.append("--no-judge")
        codes[suite] = subprocess.run(command).returncode

    meaning = {0: "thresholds met", 1: "threshold missed", 2: "could not run"}
    print("\n=== all suites ===")
    for suite, code in codes.items():
        print(f"  {suite}: exit {code} ({meaning.get(code, 'failed')})")
    return max(codes.values())


if __name__ == "__main__":
    sys.exit(main())
