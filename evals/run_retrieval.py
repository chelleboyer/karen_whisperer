#!/usr/bin/env python3
"""Retrieval: does the retail backend's product search return the right products for golden queries.

The backend is a black box here. Misses are findings about that repo (reachy_mini_retail_assistant);
they are listed in the report, not fixed, and the golden set is not weakened to hide them.

Usage:
    .venv\\Scripts\\python.exe evals\\run_retrieval.py

Needs the retail backend running (start_backend.ps1 in the reachy_mini_retail_assistant repo, port 8080).
Writes evals/results/retrieval-latest.json.
Exit code: 0 thresholds met, 1 a threshold in evals/thresholds.json missed, 2 the eval could not run.
"""

import sys
import asyncio
import argparse
import statistics
from typing import Any
from pathlib import Path

from karen_whisperer.evaluation import report, scorers
from karen_whisperer.retail_api import get_json, retail_api_url
from karen_whisperer.environment import load_env_files
from karen_whisperer.evaluation.report import ScenarioRun, SuiteReport
from karen_whisperer.evaluation.datasets import RetrievalQuery, load_thresholds, load_retrieval_queries


async def run_query(query: RetrievalQuery) -> tuple[ScenarioRun, float | None]:
    """Search for one query and score the SKUs that came back. Returns the run and its reciprocal rank."""
    data = await get_json("/api/products/search", {"q": query.query, "limit": query.k})
    if "error" in data:
        return ScenarioRun(query.id, error=f"search failed: {data['error']}", extra={"query": query.query}), None
    returned = [str(product.get("sku")) for product in data.get("products") or []]
    run = ScenarioRun(
        query.id,
        scores=[
            scorers.hit_at_k(returned, query.expected_skus, 1),
            scorers.hit_at_k(returned, query.expected_skus, query.k),
            scorers.returns_nothing(returned, query.expected_skus),
        ],
        extra={"query": query.query, "expected_skus": query.expected_skus, "returned_skus": returned},
    )
    return run, scorers.reciprocal_rank(returned, query.expected_skus)


async def run_queries(queries: list[RetrievalQuery]) -> tuple[list[ScenarioRun], dict[str, Any]]:
    """Run every query in order and return the runs with the retrieval metrics."""
    runs: list[ScenarioRun] = []
    ranks: list[float] = []
    for query in queries:
        run, rank = await run_query(query)
        runs.append(run)
        if rank is not None:
            ranks.append(rank)
        print(f"  {query.id}: {'ERROR' if run.error else {True: 'pass', False: 'FAIL', None: 'n/a'}[run.passed]}")

    def rate(key: str) -> float | None:
        outcomes = [
            score.passed for run in runs for score in run.scores if score.key == key and score.passed is not None
        ]
        return statistics.fmean(outcomes) if outcomes else None

    k = queries[0].k if queries else 3
    metrics = {
        "hit_at_1": rate("hit_at_1"),
        f"hit_at_{k}": rate(f"hit_at_{k}"),
        "mrr": statistics.fmean(ranks) if ranks else None,
        "empty_when_absent": rate("empty_when_absent"),
    }
    return runs, metrics


def main(argv: list[str] | None = None) -> int:
    """Run the retrieval eval from the command line and return the exit code."""
    parser = argparse.ArgumentParser(description="Score the retail backend's product search against golden queries.")
    parser.add_argument(
        "--only", action="append", default=[], metavar="ID", help="Run only this query id. Repeatable."
    )
    parser.add_argument("--output", type=Path, help="Write the report here instead of evals/results/.")
    args = parser.parse_args(argv)

    load_env_files()
    health = asyncio.run(get_json("/health"))
    if "error" in health:
        print(f"The retail backend is not reachable at {retail_api_url()} ({health['error']}).", file=sys.stderr)
        print(
            "Start it with start_backend.ps1 in the reachy_mini_retail_assistant repo, then run this again.",
            file=sys.stderr,
        )
        return report.EXIT_COULD_NOT_RUN

    queries = [query for query in load_retrieval_queries() if not args.only or query.id in args.only]
    suite_report = SuiteReport(
        "retrieval", report.utc_timestamp(), runtime={"backend": retail_api_url(), "health": health}
    )
    print(f"Running {len(queries)} retrieval queries against {retail_api_url()}...")
    suite_report.runs, metrics = asyncio.run(run_queries(queries))
    report.finish(suite_report, load_thresholds("retrieval"), metrics)

    path = report.write(suite_report, output=args.output)
    report.print_summary(suite_report)
    print(f"\nReport: {path}")
    return report.exit_code(suite_report)


if __name__ == "__main__":
    sys.exit(main())
