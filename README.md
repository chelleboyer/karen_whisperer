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
repo adds a profile, six tools, a policy pipeline and evals.

## What is in here

| Path | What it is |
|---|---|
| `karen_whisperer/main.py` | The app the dashboard starts. Sets up the environment, then runs the conversation app. |
| `karen_whisperer/profiles/retail_assistant/profile.md` | The prompt and the list of tools offered to the model. |
| `karen_whisperer/tools/` | Six retail tools, one file per tool, file name = tool name. |
| `karen_whisperer/policy/` | Intent and tone classifiers, policy engine, response generator, interaction records. |
| `karen_whisperer/tracing.py` | Groups transcripts and tool calls into turns; logs each locally and to LangSmith. |
| `karen_whisperer/upstream_hooks.py` | The only file that depends on conversation app internals. |
| `evals/` | Scenarios, the local and LangSmith eval runners, and the pre-migration baseline. |
| `scripts/` | Manual checks: tool registration, LangSmith credentials, Slack webhook. |
| `tests/` | Smoke tests, including a guard on the two upstream hook points. |
| `docs/PRD.md` | The enhancement PRD the policy and eval work follows. |

## Setup

Requires Python 3.11+, [uv](https://docs.astral.sh/uv/), and Reachy Mini Control (daemon) on the 1.16 line.

```powershell
uv venv --python 3.12 .venv
uv pip install --python .venv\Scripts\python.exe -e ".[dev]"
copy .env.example .env    # then fill in SLACK_WEBHOOK_URL and, optionally, the LangSmith keys
.venv\Scripts\python.exe -m pytest -q
```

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

```powershell
.venv\Scripts\python.exe evals\run_local.py          # rule-based policy stack, 10 scenarios
.venv\Scripts\python.exe evals\run_langsmith.py      # same, as a LangSmith experiment
.venv\Scripts\python.exe evals\review_feedback.py    # human feedback on live turns
```

Current results match the old repo exactly (`evals/baseline_results.json`): intent 90%, tone 40%,
policy 90%, escalation precision 100%, recall 80%. These only measure the rule-based classifiers, not
what the robot says or which tools it picks. See `plan.md` for the known gaps.

## Upgrading upstream

Change the two pins at the top of `dependencies` in `pyproject.toml`, reinstall, and run the tests.
`tests/test_upstream_hooks.py` fails if the conversation app renamed either function this app wraps.
