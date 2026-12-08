---
title: Karen Whisperer
emoji: 🛒
colorFrom: green
colorTo: blue
sdk: static
pinned: false
short_description: Diplomatic retail assistant with signal intelligence
tags:
 - reachy_mini
 - reachy_mini_python_app
---

# Karen Whisperer

A voice retail assistant for Reachy Mini. It answers product questions from a store backend, records
interaction signals, escalates patterns to Slack, and logs every conversation turn for evaluation.

It is a thin app on top of the [Reachy Mini conversation app](https://github.com/pollen-robotics/reachy_mini_conversation_app).
Nothing from upstream is copied here: the SDK and the conversation app are pinned dependencies, and this
repo adds a profile, six tools, a policy pipeline and evals of what the robot's model actually does.

## What is in here

| Path | What it is |
|---|---|
| `karen_whisperer/main.py` | The app the dashboard starts. Sets up the environment, then runs the conversation app. |
| `karen_whisperer/profiles/retail_assistant/profile.md` | The prompt and the list of tools offered to the model. |
| `karen_whisperer/tools/` | Six retail tools, one file per tool, file name = tool name. |
| `karen_whisperer/retail_api.py` | The one place that calls the retail backend. Failures come back as `{"error": ...}`. |
| `karen_whisperer/signals.py` | Storage for recorded signals and locally saved escalations (atomic writes). |
| `karen_whisperer/policy/` | Intent and tone classifiers, policy engine, banned phrases, interaction records. Analytics only: it does not steer the conversation. |
| `karen_whisperer/tracing.py` | Groups transcripts and tool calls into turns; logs each locally and to LangSmith. |
| `karen_whisperer/langsmith_client.py` | The one place that finds the LangSmith key and builds a client. |
| `karen_whisperer/upstream_hooks.py` | The only file that depends on conversation app internals. |
| `karen_whisperer/evaluation/` | Eval code: dataset loaders, the realtime text harness, scorers, the Claude judge, reports. |
| `evals/` | Datasets, thresholds, the eval runner scripts, and the pinned classifier baseline. |
| `scripts/` | Manual checks: tool registration, LangSmith credentials, Slack webhook, a typed-text voice session. |
| `tests/` | Unit tests with fakes for every network boundary, including guards on the upstream hook points. |
| `docs/PRD.md` | The enhancement PRD the policy and eval work follows. |

## Setup

Requires Python 3.11+, [uv](https://docs.astral.sh/uv/), and Reachy Mini Control (daemon) on the 1.16 line.

```powershell
uv venv --python 3.12 .venv
uv pip install --python .venv\Scripts\python.exe -e ".[dev]"
copy .env.example .env    # then fill in SLACK_WEBHOOK_URL and, optionally, the LangSmith keys
.venv\Scripts\python.exe -m pytest -q
```

The `dev` extra includes everything the evals need (`langsmith`, `anthropic`). To run only the evals from
a plain install, use `-e ".[evals]"`.

Voice uses the hosted Hugging Face realtime backend, which needs no API key. Log in once with
`hf auth login`, or set `HF_TOKEN` in `.env`.

## Running

Three processes, started in this order:

| Process | Port | How to start |
|---|---|---|
| Reachy Mini daemon | 8000 | Open **Reachy Mini Control**, with the robot powered and on USB first. |
| Retail backend (`reachy_edge`) | 8080 | `.\start_backend.ps1` in the `reachy_mini_retail_assistant` repo. |
| Karen Whisperer | 7860 | Dashboard tile at http://localhost:8000, or `.venv\Scripts\karen-whisperer.exe`. |

To make the tile appear, install this repo into the dashboard's app environment (editable, so edits apply
on the next start):

```powershell
& "<dashboard app venv>\Scripts\python.exe" -m pip install -e C:\code\karen_whisperer
```

Without the retail backend the product, promo and store tools return errors, and the robot says it
cannot look things up. Without `SLACK_WEBHOOK_URL`, escalations are saved to `data/escalations.json`.

## Data the app writes

Everything goes under `data/` in a clone (git-ignored), or the folder named by `KAREN_WHISPERER_DATA_DIR`:

- `interaction_logs.jsonl`: one line per conversation turn, with the policy decision and every tool call.
- `signals.json`, `escalations.json`: written by the signal and escalation tools.
- `instance/`: settings saved from the web UI, kept apart from the stock conversation app's.

## Tracing

Each turn (one customer utterance, the tool calls it caused, and the robot's replies) is always written to
`interaction_logs.jsonl`. With `LANGSMITH_LIVE_LOGGING=1` it is also sent to LangSmith as one
`karen_whisperer_turn` trace, with a child run per tool call (built-in tools included) and five scores:
banned phrases, escalation safety, classifier confidence, reply length, and a human-review placeholder.
Traces carry the session id, profile, prompt version and the tools on offer, so runs can be compared.

## Evals

Two kinds. **Deterministic** evals run in `pytest` and need nothing running. **Live** evals drive the real
hosted voice backend with typed text, using the same prompt, tools and session settings the robot sends,
and record which tools the model calls and what it says. No robot is needed.

| Command | What it measures | Needs |
|---|---|---|
| `evals\run_local.py` | The rule-based classifiers and policy engine on 52 labelled lines (dev and holdout split). | nothing |
| `evals\run_retrieval.py` | The retail backend's product search: hit@1, hit@3, MRR on 38 golden queries. | retail backend on 8080 |
| `evals\run_tool_selection.py` | One customer line: the right tool, with sensible arguments (32 cases). | `hf auth login` |
| `evals\run_agentic.py` | Multi-step tool use: record, check aggregates, escalate, and restraint (13 cases). | `hf auth login` |
| `evals\run_groundedness.py` | The spoken answer states only what the tools returned (16 cases). | `hf auth login`; Anthropic credentials for the judge (optional) |
| `evals\run_all.py` | The four live suites in order. | all of the above |
| `evals\run_langsmith.py` | The classifier scenarios as a LangSmith experiment. | `LANGSMITH_API_KEY` |
| `evals\review_feedback.py` | Human feedback on live turns. | `LANGSMITH_API_KEY` |

Run each with `.venv\Scripts\python.exe`. Useful flags on the live runners: `--only <case id>`,
`--repeat N`, `--no-judge`, `--fresh-session`.

**Exit codes.** 0: every threshold in `evals/thresholds.json` is met. 1: a threshold was missed. 2: the eval
could not run (no backend, no session, harness errors). A threshold of `null` is report-only.

**Reading a report.** Each run writes `evals/results/<suite>-<timestamp>.json` and `<suite>-latest.json`
(git-ignored). A report records the date, the prompt hash and the backend, then, per case, every tool call
with its arguments and result, the reply transcript, latency, and every score. A score is pass, fail, or
not evaluable (`null`, left out of pass rates). Scores named `advisory_...` are behaviour the prompt does
not ask for; they are reported and never fail a case. Harness errors are counted apart from model failures.

**Things to know.**

- The model behind the voice backend is chosen on the server and cannot be pinned, and it is not
  deterministic. Compare pass rates only between runs with the same prompt hash, and use `--repeat`.
- The voice backend is a shared service that rate-limits new sessions hard: one or two sessions, then a
  cooldown of about 14 minutes. So each suite uses **one session and wipes it after every case** (every
  conversation item is deleted and the backend confirms it), which keeps cases from influencing each
  other. A session whose wipe is not confirmed is replaced. If the backend asks for a cooldown the runner
  sits it out (`--max-wait`). `scripts\check_conversation_reset.py` proves the wipe works; run it after an
  upstream or backend change. `--fresh-session` opens a new session per case instead, which takes hours.
- Latency is measured from typed text, so it excludes speech-to-text and under-states what a customer hears.
- A live eval never writes to `data/` and never posts to Slack: the signal tools run in a throwaway
  directory with `SLACK_WEBHOOK_URL` removed, and robot tools (movement, camera) are never executed.
- The groundedness judge is Claude (`KAREN_JUDGE_MODEL`, default `claude-opus-5-5`). Without the
  `anthropic` package or credentials it is skipped, reported as skipped, and never counted as a pass.
- `scripts\check_realtime_session.py` is the quickest check that the voice backend answers typed text.

`tests/test_migration_baseline.py` pins the classifier results in `evals/baseline_results.json`. After a
deliberate classifier or scenario change, regenerate it with `evals\run_local.py --write-baseline` and
report the old and new numbers. Current numbers and known gaps are in `plan.md`.

## Upgrading upstream

Change the two pins at the top of `dependencies` in `pyproject.toml`, reinstall, and run the tests.
`tests/test_upstream_hooks.py` fails if the conversation app renamed or reshaped a function this app wraps or borrows.
