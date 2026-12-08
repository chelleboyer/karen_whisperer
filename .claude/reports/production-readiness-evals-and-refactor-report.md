# Implementation Report — Production readiness: refactor plus full evals

**Plan**: `.claude/plans/production-readiness-evals-and-refactor.md`   **Branch**: `feature/production-readiness-evals-and-refactor`   **Status**: COMPLETE (baselines are one pass each; `--repeat 3` not run)

Every task in the plan is implemented and verified. The first live baselines were recorded with one
pass per suite. Two things were not done: the Claude judge has not run against the real API (no Anthropic
credentials on this machine), and the baselines were not repeated three times.

## Summary

The codebase was deduplicated and brought under ruff and strict mypy, every retail tool now returns
`{"error": ...}` instead of raising or inventing data, and the classifiers moved to word-boundary
matching with a regenerated baseline. A harness of our own drives the real hosted voice backend with
typed text, using upstream's own session builder through `upstream_hooks.py`, and four eval suites sit
on top of it: tool selection, agentic tool use, retrieval and groundedness, with deterministic scorers,
an optional Claude judge, JSON reports and threshold-gated exit codes.

## Tasks completed

Phase 1
- 1 → `pyproject.toml` (UPDATE): `ruff`, `mypy`, `anthropic`; ruff and mypy config.
- 2 → `tests/test_retail_tools.py`, `tests/test_signal_tools.py` (CREATE): characterization tests written before the refactor.

Phase 2
- 3 → `karen_whisperer/retail_api.py` (CREATE)
- 4 → `tools/lookup_product.py`, `get_active_promos.py`, `get_store_info.py` (UPDATE)
- 5 → `karen_whisperer/signals.py`, `tools/record_interaction_signal.py`, `tools/check_signal_aggregates.py` (UPDATE)
- 6 → `tools/escalate_to_slack.py` (UPDATE)
- 7 → `policy/banned_phrases.py` (CREATE), `policy/response_generator.py` (DELETE), `tracing.py`, `policy/interaction_logger.py` (UPDATE)
- 8 → `policy/matching.py`, `policy/pipeline.py` (CREATE), `policy/policy_engine.py`, both classifiers (UPDATE)
- 9 → `evaluation/__init__.py`, `evaluation/datasets.py`, `evaluation/classifier_eval.py` (CREATE), `evals/run_local.py`, `tests/test_migration_baseline.py` (UPDATE)
- 10 → `karen_whisperer/langsmith_client.py` (CREATE), `evals/run_langsmith.py`, `evals/review_feedback.py`, `scripts/verify_langsmith.py`, `tracing.py` (UPDATE)
- 11 → lint and types across the repo
- 12 → platform check passes

Phase 3
- 13 → `evals/scenarios.json` (UPDATE): 52 scenarios, 30 dev and 22 holdout.
- 14 → `policy/matching.py`, both classifiers, `evaluation/classifier_eval.py` (UPDATE), `tests/test_classifiers.py` (CREATE)
- 15 → `evals/baseline_results.json` regenerated on purpose, `tests/test_migration_baseline.py` docstring (UPDATE)

Phase 4
- 16 → `scripts/check_realtime_session.py` (CREATE). Outcome: branch 1, no robot needed. Also `scripts/check_conversation_reset.py` (CREATE), see Deviations.
- 17 → `karen_whisperer/upstream_hooks.py`, `tests/test_upstream_hooks.py` (UPDATE)
- 18 → `evaluation/harness.py`, `tests/test_eval_harness.py` (CREATE)
- 19 → `evaluation/scorers.py`, `tests/test_eval_scorers.py` (CREATE)
- 20 → `evaluation/judge.py`, `tests/test_eval_judge.py` (CREATE)
- 21 → `evaluation/report.py` (CREATE)

Phase 5
- 22 → `evals/datasets/tool_selection.json` (32), `agentic.json` (13), `groundedness.json` (16), `retrieval.json` (38), `tests/test_eval_datasets.py` (CREATE)
- 23 → `evals/run_retrieval.py` (CREATE), run in full.
- 24 → `evals/run_tool_selection.py`, `run_agentic.py`, `run_groundedness.py`, `run_all.py` (CREATE). Verified end to end with `--only ts_product_001`.
- 25 → `evals/thresholds.json` (CREATE). First baselines recorded in `plan.md`, one pass each; thresholds for tool selection and retrieval proposed, not set.

Phase 6
- 26 → `README.md`, `plan.md`, `AGENTS.md`, `.env.example`, `.gitignore` (UPDATE)
- 27 → validation levels 1-3 run; level 4 partly.

## Tests added

197 tests pass (14 before). New files: `test_retail_tools.py`, `test_signal_tools.py`,
`test_classifiers.py`, `test_eval_datasets.py`, `test_eval_scorers.py` (scorers and report),
`test_eval_harness.py`, `test_eval_judge.py`; additions to `test_upstream_hooks.py`. No test needs the
robot, daemon, retail backend, Slack, LangSmith, Hugging Face or Anthropic.

## Validation results

| Check | Result |
|---|---|
| `ruff check .` | pass |
| `ruff format --check .` | pass |
| `mypy` (strict, 45 files) | pass |
| `pytest -q -W error::DeprecationWarning` | 197 passed |
| `scripts/verify_tools.py` | 14 registered, all 12 profile tools present |
| `reachy-mini-app-assistant check .` | pass (needs `PYTHONUTF8=1` on this console) |
| `evals/run_local.py` | runs; **exit 1**: overall intent accuracy 82.7% is below the 90% threshold |
| `scripts/check_realtime_session.py` | pass: tool call returned with no robot |
| `evals/run_retrieval.py` | ran: hit@1 64%, hit@3 64%, MRR 0.64 (report-only) |
| `evals/run_tool_selection.py --only ts_product_001` | pass, report written |
| `scripts/check_conversation_reset.py` | pass: a wiped session forgets name, number and looked-up product |
| `evals/run_tool_selection.py` | exit 0: 32 cases, 100% (report-only) |
| `evals/run_agentic.py` | **exit 1**: 13 cases, 61.5% against a threshold of 85% |
| `evals/run_groundedness.py` | exit 0: 16 cases, 93.8% on deterministic checks; judge skipped (no credentials) |
| `evals/run_all.py --repeat 3` | **not run**: suites were run one at a time, one pass each |
| Safety check | `data/` untouched; Slack webhook removed for every live case |
| `evals/run_langsmith.py --reset-dataset` (optional) | not run |

Classifier numbers, old → new on the same 52 scenarios: intent 69.2 → 82.7, tone 71.2 → 86.5, policy
76.9 → 86.5, escalation precision 87.5 → 100, recall 63.6 → 72.7. Holdout intent 59.1 → 59.1.

## Deviations from the plan

- **One session per suite, wiped after every case, instead of one session per case.** The plan said never
  to reuse a session, to stop cases influencing each other. The hosted backend allows one or two new
  sessions and then imposes a cooldown of about 14 minutes, which made one session per case about 7 hours
  a pass. With the user's approval, `RealtimeSession.reset()` deletes every conversation item after each
  case and waits for the backend to confirm each deletion; a session whose wipe is not confirmed is
  replaced. `scripts/check_conversation_reset.py` shows a wiped session no longer knows facts and a tool
  result it knew before the wipe. All 61 wipes in the baseline runs were confirmed. `--fresh-session`
  restores one session per case.
- **`--rescore REPORT`** was added to the live runners: it scores recorded conversations again without
  opening a session. The published baseline numbers come from it, because two scorers were tightened
  after reading the first transcripts (see below). It is also how the judge can be added later.
- **Two scorers were changed after the first run, from the transcripts.** The location pattern in
  `abstains_when_not_found` now matches "in the automotive section" and "near the back" and no longer
  matches "shelf location"; this turned one groundedness pass into a fail (100% → 93.8%).
  `numbers_grounded` accepts "34 dollars and 99 cents" for 34.99. Both have tests using the real replies.
- **Baselines are one pass, not `--repeat 3`.**

- **Baseline commit.** The repo had one empty commit and every file untracked. With the user's approval the
  pre-refactor state was committed on `develop` (`affb088`) before branching, so the feature diff shows
  only this work.
- **Scenario count is 52, not about 40.** More cases per intent and tone; nothing was moved between splits.
- **`count_sentences` no longer splits on the dot in a price.** The old rule counted "$6.99." as two
  sentences, which would have failed most price answers. This changes the `response_length_ok` score on
  live traces slightly.
- **`combine-as-imports` and a `D301` ignore were added to the ruff config**, and `.claude` is excluded,
  so the existing house-style files pass unchanged and ruff does not reformat code blocks in the plan.
- **mypy override for `karen_whisperer.tools.*`** (`disallow_subclassing_any = false`) instead of six
  ignores: upstream ships no type information.
- **`retail_api.clamp`** was added so out-of-range or non-numeric limits never raise.
- **`append_escalation` keeps an unreadable escalation file** as `escalations.json.unreadable` instead of
  silently overwriting it.
- **One `LiveCase` dataclass and `load_live_cases`** serve the three model datasets (the plan asked for a
  dataclass per file); each suite still has its own loader with its own rules.
- **`evaluation/live_suite.py` (not in the plan's file list)** holds the shared runner so the three
  scripts are a few lines each. `evaluation.prepare_environment()` was added for the same reason.
- **Extra argument check `contains_any`, extra scorers `facts_stated` and `returns_nothing`.**
- **The stand-in borrows upstream's `get_current_voice` and `_resolve_backend_voice`** rather than calling
  `prompts.get_session_voice` itself, and `upstream_hooks.turn_latency` wraps upstream's latency parser.
  All are covered by signature guards.
- **No `--robot` flag on the runners**: the spike chose branch 1. The spike script keeps it.
- **The signal and escalation tools run for real in every live case** (in the isolated directory), not only
  where a case lists them; backend tools are scripted, with realistic defaults for unscripted calls.
- **Advisory, not hard:** the two-sentence limit (PRD only, not in the prompt), recording a signal in the
  tool-selection suite, promo checks after a lookup, the manager-request escalation, and the number check
  outside the groundedness suite.
- **Rate-limit handling was added** (`RateLimited`, `--pause`, `--max-wait`): the runners wait out a
  cooldown the backend asks for and stop with exit 2 if it is longer than `--max-wait`.
- **No server-side refusal fallback on the judge call.** A refusal returns no verdict and is reported as
  skipped, as the plan specifies.
- **Groundedness tool results are built from the backend's sample data** in the real response shape, not
  captured from live responses.
- **Tool failure messages were kept as they were**, including "Let me try to help from memory".

## Issues encountered

- **Voice backend rate limit.** New sessions get a "behavior_cooldown" of about 14 minutes after one or
  two sessions. A first attempt at one session per case was stopped after 3 cases in 35 minutes. Solved
  with the session wipe described under Deviations.
- **The judge's missing-credentials error is a `TypeError` raised on the first request**, not at
  construction. The first groundedness run logged it 16 times; it now disables the judge after one attempt.
- **No Anthropic credentials on this machine**, so the judge has only run against a fake client, and the
  groundedness number rests on the deterministic checks.
- **Holdout intent accuracy stayed at 59%.** Reported as is.
- The Bash heredocs in this environment mangle some quoted scripts; edits were moved to script files.
- The retail backend was started with its own `start_backend.ps1` for the retrieval run and stopped
  afterwards. Running it rewrites that repo's `data/cache.db`, as any start does.

## Addendum: judge run

After the user added an API key, the Claude judge (`claude-opus-5-5`) was run over the 16 recorded
groundedness conversations with `--rescore`: 16 verdicts, 15 grounded, pass rate unchanged at 93.8%. The
one ungrounded reply is the invented location when the backend is down, which the deterministic check
also catches. Statements above that the judge had only run against a fake client predate this.
