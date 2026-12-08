# Feature: Production readiness — refactor plus full evals (tool selection, agentic tool use, RAG)

The following plan should be complete, but it is important that you validate documentation and codebase
patterns and task sanity before you start implementing.

Pay special attention to naming of existing utils, types and models. Import from the right files.

Read `AGENTS.md` and `agents.local.md` first. The rules in `AGENTS.md` override anything here if they conflict.

## Feature Description

Karen Whisperer is a thin Reachy Mini voice app: a retail profile, six tools, a rule-based policy pipeline
used for analytics, turn tracing, and a 10-scenario eval of the classifiers only. This work makes it
production-ready in two halves:

1. **Refactor.** Remove duplicated and unused code, make every tool obey the "return `{"error": ...}`, never
   raise" rule, fix the brittle substring classifiers, remove label leakage from the evals, and add `ruff`
   and `mypy`.
2. **Full evals.** Add evaluations of what the robot's model actually does, by driving the real hosted voice
   backend with typed text:
   - **Tool selection**: does one customer line trigger the right tool with sensible arguments.
   - **Agentic tool use**: multi-step chains (record signal → check aggregates → escalate) and restraint.
   - **RAG**: retrieval quality of the retail backend (black box) and groundedness of the spoken answer.

## User Story

As the owner of the Karen Whisperer app
I want a clean codebase and repeatable evaluations of tool selection, multi-step tool use and grounded answers
So that I can change prompts, tools and classifiers with evidence, and know the robot is fit to put in a store.

## Problem Statement

- Today's evals measure only the rule-based classifiers, on 10 scenarios, with label leakage
  (`compliance_sensitive` is set from the expected answer). Nothing measures which tools the model calls or
  whether its answers match what the tools returned.
- The classifiers are substring matchers (`"sue"` matches "issue", `"law"` matches "lawn", any question is
  "confused", "angry" needs a `!` that speech-to-text rarely emits).
- The same logic exists in several places (retail API call ×3, `_contains_any` ×2, classify→decide ×3,
  scenario loading ×2, LangSmith key lookup ×5), and some code is unused.
- Two tools can raise, one returns a failure without `error`, and one invents a fact on failure
  (`get_store_info` returns `"hours": "We're open 24/7"` when the backend is down).
- No linter or type checker is configured.

## Solution Statement

- Extract shared helpers (`retail_api.py`, `policy/matching.py`, `policy/pipeline.py`,
  `policy/banned_phrases.py`, `langsmith_client.py`), delete dead code, fix the tool error contract.
- Replace substring matching with word-boundary matching, expand the classifier scenarios with a dev/holdout
  split, and regenerate `evals/baseline_results.json` (a deliberate, announced change).
- Build a small eval harness of our own on the `openai` SDK that upstream already pins. It opens a realtime
  session with **the same session config the robot sends** (obtained by calling upstream's own builder through
  `upstream_hooks.py`), sends customer lines as `input_text`, records every tool call and the reply
  transcript, and feeds tool results back from scripted fixtures or from our real retail tools.
- Score with deterministic checks first; add a Claude judge (optional dependency) for groundedness and tone.
- Deterministic evals run in `pytest`. Live evals are manual commands that write a report and exit non-zero
  below thresholds.

## Out of Scope / Non-Goals

- Not included: making the policy engine steer the live conversation. It stays analytics only (answer 4).
- Not included: any change to the retail backend repo (`C:\code\reachy_mini_retail_assistant`). Retrieval is
  measured as a black box; findings are reported, not fixed (answer 2).
- Not included: Deep Agents / LangChain / LangGraph. Compared in NOTES, not used (answer 1).
- Not included: CI. There is no GitHub remote (answer 6).
- Not included: audio-in evals (speech-to-text quality, barge-in, VAD). The harness sends text.
- Not included: uploading the new live evals to LangSmith as experiments. `evals/run_langsmith.py` keeps
  working for the classifier scenarios; extending it is a follow-up.
- Not changing: `profile.md` prompt text. The evals are expected to expose prompt gaps (for example the prompt
  never names `lookup_product`); tuning the prompt against the evals is the next piece of work.
- Not changing: turn-tracing behaviour, the upstream pins, the platform structure (`reachy_mini_apps` entry
  point, README front matter, root `index.html` / `style.css`).
- Not doing: the on-robot migration checklist in `plan.md`. It is independent and still the user's.

## Feature Metadata

**Feature Type**: Refactor + New Capability
**Estimated Complexity**: High
**Primary Systems Affected**: `karen_whisperer/tools/`, `karen_whisperer/policy/`, `karen_whisperer/upstream_hooks.py`,
`karen_whisperer/tracing.py`, `evals/`, `tests/`, `scripts/`, `pyproject.toml`
**Dependencies**: `openai==2.28.0` (already installed, pinned by upstream), `httpx`, `pydantic` (already
installed transitively); new optional `anthropic` (evals extra); new dev tools `ruff`, `mypy`.
External services for live evals: the hosted Hugging Face realtime backend (needs `hf auth login` or
`HF_TOKEN`), the retail backend on `http://127.0.0.1:8080`, optionally the Anthropic API.

## Related Work

**Implements**: the "Proposed: production readiness (evals + refactor), answered 2026-12-08" section of
`plan.md` (seven recorded answers).   ·   **Epic**: none. `docs/PRD.md` sections 7, 9 and 10 set the targets.

**Back-references**:

- `plan.md` — "Next: the three remaining fixes" lists the issues this plan closes (2 and 3) and the one it
  leaves (1, policy steering).

**Forward-references**:

- (none yet) Expected follow-ups: prompt tuning against these evals; policy steering; LangSmith experiments
  for the live suites.

---

## CONTEXT REFERENCES

### Relevant Codebase Files — IMPORTANT: YOU MUST READ THESE FILES BEFORE IMPLEMENTING!

Standard to mirror (newer modules):

- `karen_whisperer/tracing.py` (whole file) — Why: the house style for new code: module docstring, one-line
  docstrings on everything, `dataclass`, modern typing (`dict[str, Any]`, `str | None`), `%s` logging, import
  ordering. Lines 170-179 are one of the three copies of classify → decide.
- `karen_whisperer/upstream_hooks.py` (whole file) — Why: the only module allowed to touch upstream internals;
  the new session helpers go here.
- `karen_whisperer/environment.py`, `karen_whisperer/paths.py` — Why: `configure()` must run before upstream
  is imported; `data_dir()` honours `KAREN_WHISPERER_DATA_DIR`.
- `karen_whisperer/signals.py` — Why: shared signal storage; `save_signals` swallows errors today.
- `tests/test_upstream_hooks.py` — Why: pattern for guarding upstream signatures and for calling an unbound
  upstream method on a stand-in object (lines 43-55).
- `tests/test_tracing.py` (lines 75-88 `FakeLangSmithClient`) — Why: pattern for fakes instead of network.
- `tests/conftest.py` — Why: isolates the data dir and calls `configure()` before upstream is imported.
- `scripts/verify_tools.py` — Why: pattern for a script that calls `configure()` and then imports upstream.

Code to refactor (older modules):

- `karen_whisperer/tools/lookup_product.py`, `get_active_promos.py`, `get_store_info.py` — three copies of the
  retail GET call and its error handling (`RETAIL_API_URL` and `_TIMEOUT` read at import in each).
- `karen_whisperer/tools/record_interaction_signal.py`, `check_signal_aggregates.py` — no `try`, so they can
  raise (`s["entity"]` KeyError on a malformed row, `datetime.fromisoformat`); both use deprecated
  `datetime.utcnow()`.
- `karen_whisperer/tools/escalate_to_slack.py` — lines 226-230 return `success: False` with no `error`;
  `recommendation: str = None` typing; `datetime.utcnow()` at 175; f-string without placeholders at 160.
- `karen_whisperer/policy/intent_classifier.py` (lines 31-33), `tone_classifier.py` (lines 61-63) — duplicated
  `_contains_any`; tone line 76 `"!" in text or "!!" in text`; line 84 `text.endswith("?")`.
- `karen_whisperer/policy/policy_engine.py` — `compliance_sensitive` parameter (lines 41, 60-66) duplicates the
  intent branch at 130-136; lines 146-157 return the same decision twice.
- `karen_whisperer/policy/response_generator.py` — only `BANNED_PHRASES` (lines 23-28) is used.
- `karen_whisperer/policy/interaction_logger.py` (lines 53-97) — `auto_scores`; holds the sentence-count rule.
- `evals/run_local.py` — lines 76-86 classify → decide with label leakage at 83-85; lines 153-176
  `maybe_log_eval_to_langsmith` (delete); lines 41-57 scenario loader.
- `evals/run_langsmith.py` — lines 81-83 scenario loader; 85-98 label leakage in `_scenario_to_example`;
  139-166 `policy_stack` (third copy of classify → decide); 228-252 unused `aggregate_summary`; 258-271 key lookup.
- `evals/review_feedback.py` (line 53), `scripts/verify_langsmith.py` (line 19),
  `karen_whisperer/tracing.py` (line 227), `karen_whisperer/environment.py` (lines 39-41) — the other
  LangSmith key lookups.
- `tests/test_migration_baseline.py` — pins the classifier output; imports `run_local` through `sys.path`.
- `evals/scenarios.json`, `evals/baseline_results.json` — the 10 scenarios and the pinned results.

Upstream (read only, never edit), under `.venv/Lib/site-packages/reachy_mini_conversation_app/`:

- `huggingface_realtime.py`
  - 101-112 `to_realtime_tools_config(tool_specs)`.
  - 91 and roughly 130-164: the `speech_to_speech.turn_latency` metadata on `response.done`.
  - 166-177 `_build_openai_compatible_client_from_realtime_url`.
  - 522-545 `_get_session_config(self, tool_specs)` — uses `self.instance_path` and `self.get_current_voice()`.
  - 951-971 `say()` — the text-input pattern: `conversation.item.create` with `input_text`, then `response.create`.
  - 1147-1153 how a tool result is sent back (`function_call_output`, `output=json.dumps(result)`).
  - 1219-1232 a follow-up `response.create` is sent only when a tool in the batch has `needs_response` or errored.
  - 1249-1252 `client.realtime.connect(**connect_kwargs)` with `extra_query`, then `conn.session.update(...)`.
  - 1459-1465 tool calls arrive as `response.function_call_arguments.done` with `.name`, `.arguments`, `.call_id`.
  - 1667-1721 `_build_realtime_client(self)` — uses `self.deps.reachy_mini.client.get_status(wait=False).hardware_id`
    (only `AssertionError`, `ConnectionError`, `TimeoutError` are caught, and `hardware_id` is simply omitted
    from the request when unavailable) and sets `self._realtime_connect_query`.
- `tools/core_tools.py` — `Tool` (63-94, `needs_response`), `initialize_tools` (445), `get_tool_specs` (484),
  `get_tools` (492), `_dispatch_tool_call` (500-535).
- `prompts.py` 37-72 `get_session_instructions(instance_path)` — prepends memory facts unless
  `REACHY_MINI_MEMORY_ENABLED=0`.
- `profile_toolsets.py` 23, 41-45 — with `instance_path=None`, tool overrides are read from
  `./external_content/` relative to the working directory. Always pass an explicit instance path in evals.

Retail backend (read only), `C:\code\reachy_mini_retail_assistant\reachy_edge\`:

- `api/routes.py` 38-72 response models; 79-136 `GET /api/products/search?q=&limit=` (limit 1-20) returns
  `{products: [{sku, name, category, location, price, description, relevance_score}], query, result_count,
  search_time_ms, cache_hit}`; 144-186 `GET /api/promos/active?limit=&product_sku=` returns
  `{promos: [{id, description, sku, category, discount_percent, priority}], count}`; 192+ `GET /api/store/info`.
- `data/sample_products.py` — the 44 sample products (SKUs such as `FUEL-WASH-007` "Rain-X Windshield Washer
  Fluid", `SNACK-REDBULL-402`, `SNACK-COFFEE-301`, `SERV-SHOWER-001`). Source for the golden sets.
- `data/sample_promos.py` — six promos. Note two promo SKUs (`FOOD-HOTDOG-001`, `BEV-COFFEE-001`) do not exist
  in the product list (`FOOD-HOT-605`, `SNACK-COFFEE-301`). Record as a finding; do not fix.

### New Files to Create

Package:

- `karen_whisperer/retail_api.py` — one async GET helper for the retail backend that never raises.
- `karen_whisperer/langsmith_client.py` — one place that finds the LangSmith key and builds a client.
- `karen_whisperer/policy/matching.py` — word-boundary `contains_any`.
- `karen_whisperer/policy/pipeline.py` — `evaluate_transcript()`, the single classify → decide function.
- `karen_whisperer/policy/banned_phrases.py` — `BANNED_PHRASES`, `find_banned_phrases`, `count_sentences`
  (replaces `response_generator.py`).
- `karen_whisperer/evaluation/__init__.py`
- `karen_whisperer/evaluation/datasets.py` — typed loaders for every dataset file.
- `karen_whisperer/evaluation/classifier_eval.py` — `evaluate_scenarios` (moved from `evals/run_local.py`).
- `karen_whisperer/evaluation/harness.py` — the realtime text harness and tool executors.
- `karen_whisperer/evaluation/scorers.py` — deterministic scorers.
- `karen_whisperer/evaluation/judge.py` — optional Claude judge.
- `karen_whisperer/evaluation/report.py` — aggregate, write JSON and a printed summary, apply thresholds.

Evals:

- `evals/datasets/tool_selection.json`, `evals/datasets/agentic.json`, `evals/datasets/retrieval.json`,
  `evals/datasets/groundedness.json`
- `evals/thresholds.json`
- `evals/run_tool_selection.py`, `evals/run_agentic.py`, `evals/run_retrieval.py`, `evals/run_groundedness.py`,
  `evals/run_all.py`
- `scripts/check_realtime_session.py` — the spike: can a text session be opened without the robot.

Tests:

- `tests/test_retail_tools.py`, `tests/test_signal_tools.py`, `tests/test_classifiers.py`,
  `tests/test_eval_datasets.py`, `tests/test_eval_scorers.py`, `tests/test_eval_harness.py`,
  `tests/test_eval_judge.py`

Deleted: `karen_whisperer/policy/response_generator.py`.

### Relevant Documentation — YOU SHOULD READ THESE BEFORE IMPLEMENTING!

- [OpenAI Realtime client events](https://platform.openai.com/docs/api-reference/realtime-client-events)
  - Sections: `session.update`, `conversation.item.create`, `response.create`.
  - Why: the hosted backend speaks this protocol. The installed SDK (`openai==2.28.0`) is the authority on
    names; when the docs and the SDK disagree, mirror what upstream's `huggingface_realtime.py` does.
- [OpenAI Realtime server events](https://platform.openai.com/docs/api-reference/realtime-server-events)
  - Sections: `response.function_call_arguments.done`, `response.output_audio_transcript.done`, `response.done`, `error`.
  - Why: the events the harness consumes.
- [Anthropic structured outputs](https://platform.claude.com/docs/en/build-with-claude/structured-outputs)
  - Why: the judge uses `client.messages.parse(..., output_format=<pydantic model>)` and reads `response.parsed_output`.
- [Ruff configuration](https://docs.astral.sh/ruff/configuration/) and
  [isort settings](https://docs.astral.sh/ruff/settings/#lintisort) — Why: `length-sort`, `lines-after-imports`.
- [mypy configuration](https://mypy.readthedocs.io/en/stable/config_file.html) — Why: per-module overrides.
- [httpx MockTransport](https://www.python-httpx.org/advanced/transports/#mock-transports) — Why: testing the
  retail helper without a backend.
- Upstream `pyproject.toml` at tag v1.3.1
  (https://github.com/pollen-robotics/reachy_mini_conversation_app/blob/v1.3.1/pyproject.toml) — Why: the ruff
  and mypy settings to mirror (reproduced under Patterns below).

### Patterns to Follow

**Module and function style** (from `karen_whisperer/signals.py`, `tracing.py`): module docstring first; a
one-line imperative docstring on every public function and class; `logger = logging.getLogger(__name__)`;
`%s`-style logging, not f-strings; modern typing; no `from __future__ import annotations` above the docstring
(the older policy modules put it there, which makes the "docstring" a dead string — fix as you touch them).

**Import ordering** (length-sorted, as in `tracing.py:11-31`):

```python
import os
import json
import time
import logging
from uuid import uuid4
from typing import Any
from dataclasses import field, dataclass

from karen_whisperer.policy.policy_engine import decide_policy
```

Two blank lines after imports. Third-party before first-party, first-party (`karen_whisperer`) in its own block.

**Upstream access without copying** (from `tests/test_upstream_hooks.py:43-51`): call the upstream function
unbound on a small stand-in object that supplies only the attributes it reads.

```python
class Handler:
    _transcript_observer = staticmethod(lambda role, text, final: seen_by_upstream.append((role, text, final)))

ConversationHandler._emit_transcript(Handler(), "user", "where is the coffee", True)
```

**Environment before upstream** (from `scripts/verify_tools.py:13-20`):

```python
from karen_whisperer.environment import configure


configure()

from reachy_mini_conversation_app.tools import core_tools  # noqa: E402
```

Any module that imports `reachy_mini_conversation_app` at module level may only be imported after
`configure()`. In this plan that is `upstream_hooks.py`, `evaluation/harness.py` and the tool files. Everything
else in `karen_whisperer/evaluation/` and `karen_whisperer/policy/` must stay importable without upstream.

**Tool shape** (from `AGENTS.md` and `tools/lookup_product.py`): one `Tool` subclass per file, `name` equals
the file name, absolute imports from `karen_whisperer`, `async def __call__(self, deps, ..., **kwargs)`.

**Tool error contract (target)**: every failure path returns a dict that contains `"error": <str>`. Other keys
the model already relies on (`found`, `has_promos`, `message`, `success`) stay.

**Tests**: plain functions named as sentences (`test_a_user_utterance_starts_a_turn_...`), `asyncio.run(...)`
for async code (no pytest-asyncio), fakes instead of network, `monkeypatch` for environment.

**Ruff and mypy settings to mirror from upstream** (adapt names):

```toml
[tool.ruff]
line-length = 119
exclude = [".venv", "dist", "build", "**/__pycache__", "*.egg-info", ".mypy_cache", ".pytest_cache"]

[tool.ruff.lint]
select = ["E", "F", "W", "I", "C4", "D"]
ignore = ["E501", "D100", "D203", "D213"]

[tool.ruff.lint.isort]
length-sort = true
lines-after-imports = 2
no-lines-before = ["standard-library", "local-folder"]
known-first-party = ["karen_whisperer"]
split-on-trailing-comma = true

[tool.ruff.format]
quote-style = "double"

[tool.mypy]
python_version = "3.12"
files = ["karen_whisperer", "evals", "scripts"]
ignore_missing_imports = true
strict = true
show_error_codes = true
warn_unused_ignores = true
```

**Anti-patterns to avoid**

- Copying upstream code into this repo, or importing upstream internals outside `upstream_hooks.py`.
- Reading `RETAIL_API_URL` at import time (tests and evals need to change it).
- A tool that reports success after a failed write (`save_signals` swallows the error today).
- Inventing facts in a tool's failure result.
- Tuning the classifiers on the same scenarios that report their accuracy.
- Running a live eval against the user's real `data/` directory or posting to the real Slack webhook.

---

## IMPLEMENTATION PLAN

Phases run top to bottom by default.

### Phase 1: Tooling and safety net

Add `ruff`, `mypy` and the `anthropic` extra, and write characterization tests for the tools **before**
changing them, so the refactor is checked against today's behaviour.

### Phase 2: Refactor (no intended behaviour change, except the listed contract fixes)

**Depends on:** Phase 1.

Shared helpers, deletions, tool error contract, lint and type cleanup. At the end of this phase
`tests/test_migration_baseline.py` must still pass against the **unchanged** `evals/baseline_results.json`.
(Removing the label leakage does not change the numbers: the only scenario it touched, `compliance_001`, is
already classified `compliance_sensitive` by intent.)

Intended behaviour changes in this phase, all in tool results:

- failure results always carry `error`;
- `get_store_info` no longer returns `"hours": "We're open 24/7"` on failure;
- `record_interaction_signal` returns an error when the write fails instead of `success: True`;
- stored timestamps become timezone-aware UTC (naive ones already on disk are read as UTC).

### Phase 3: Classifier fixes and expanded scenarios

**Depends on:** Phase 2 (uses `policy/matching.py`, `policy/pipeline.py`).
**Independent of:** Phases 4-6.

Word-boundary matching, tone rules that do not depend on punctuation, about 40 scenarios with a dev/holdout
split, regenerated baseline. This is the deliberate classifier change `AGENTS.md` asks you to announce.

### Phase 4: Eval foundation

**Depends on:** Phase 2 (uses `retail_api.py`, `banned_phrases.py`).
**Independent of:** Phase 3 — can run in a parallel worktree.

The spike, the upstream session helpers, the harness, scorers, judge and report modules, all unit-tested with
fakes.

### Phase 5: Eval suites

**Depends on:** Phase 4.

Datasets, the four runner scripts, thresholds, first live runs, recorded baselines.

### Phase 6: Documentation and hand-back

Update `README.md`, `plan.md`, `AGENTS.md`, `.env.example`, `.gitignore`. Run everything.

---

## STEP-BY-STEP TASKS

IMPORTANT: Execute every task in order, top to bottom. Each task is atomic and independently testable.

Commands are written for Git Bash from the repo root. `PY` means `.venv/Scripts/python.exe`.

### Phase 1

### 1. UPDATE `pyproject.toml`

- **IMPLEMENT**: Set `evals = ["langsmith>=0.5", "anthropic>=1.0"]` and
  `dev = ["pytest", "ruff", "mypy", "langsmith>=0.5", "anthropic>=1.0"]`. Add the `[tool.ruff]`,
  `[tool.ruff.lint]`, `[tool.ruff.lint.isort]`, `[tool.ruff.format]` and `[tool.mypy]` blocks from Patterns.
  Add `[tool.ruff.lint.per-file-ignores]` with `"tests/**" = ["D"]`. Then reinstall:
  `uv pip install --python .venv/Scripts/python.exe -e ".[dev]"`.
- **GOTCHA**: Before fixing any lint, run `PY -m ruff check --select I karen_whisperer/tracing.py
  karen_whisperer/upstream_hooks.py karen_whisperer/main.py karen_whisperer/signals.py tests`. The isort
  settings are correct when these files, which already follow the house order, report nothing. Adjust
  `no-lines-before` / `known-first-party` / `known-third-party` until they do; do not reorder those files to
  suit the config. `main.py` has deliberate `# noqa: E402` imports after `configure()`.
- **GOTCHA**: `anthropic` 1.x uses `httpx2`; `httpx2` is already installed. Do not pin `openai`; upstream pins it.
- **VALIDATE**: `PY -m ruff --version && PY -m mypy --version && PY -c "import anthropic; print(anthropic.__version__)" && PY -m pytest -q`
- **SATISFIES**: AC 6

### 2. CREATE `tests/test_retail_tools.py` and `tests/test_signal_tools.py` (characterization)

- **IMPLEMENT**: Pin today's success-path behaviour of the six tools so Phase 2 cannot change it by accident.
  - Retail tools: patch `httpx.AsyncClient` in each tool module (today) with a client built on
    `httpx.MockTransport`. Cover: products found, no products, promos found with `product_sku` passed through,
    no promos, store info passthrough.
  - Signal tools: record three signals for one entity (one unresolved, one angry), then assert
    `check_signal_aggregates` returns `count == 3`, the right `unresolved_ratio`,
    `negative_sentiment_ratio`, `average_confidence`, and at most five `recent_signals`; an unknown entity
    returns `count == 0`; entity matching is case-insensitive; a signal older than `window_hours` is excluded.
- **PATTERN**: `tests/test_profile_and_tools.py:44-56` (tools obtained from `core_tools.get_tools()`, called
  with `deps=None`, `asyncio.run`).
- **GOTCHA**: `tests/conftest.py` gives the whole session one temp data dir, and other tests write
  `signals.json`. Use a unique entity name per test, or `monkeypatch.setenv("KAREN_WHISPERER_DATA_DIR",
  str(tmp_path))` (`data_dir()` reads the variable on every call).
- **GOTCHA**: Do not assert failure-path shapes here; those change in Phase 2 and get their tests there.
- **VALIDATE**: `PY -m pytest -q tests/test_retail_tools.py tests/test_signal_tools.py`
- **SATISFIES**: AC 1

### Phase 2

### 3. CREATE `karen_whisperer/retail_api.py`

- **IMPLEMENT**:
  - `DEFAULT_RETAIL_API_URL = "http://localhost:8080"`, `SERVICE_UNAVAILABLE = "service_unavailable"`.
  - `retail_api_url() -> str` and `retail_api_timeout() -> float`, both reading the environment at call time
    (`RETAIL_API_URL`, `RETAIL_API_TIMEOUT`, default 5).
  - `async def get_json(path: str, params: dict[str, Any] | None = None, *, transport: httpx.AsyncBaseTransport | None = None) -> dict[str, Any]`.
    Returns the decoded JSON object on success. Never raises: `httpx.ConnectError` and `httpx.TimeoutException`
    return `{"error": SERVICE_UNAVAILABLE}` with a `logger.warning`; any other exception (HTTP status,
    bad JSON, non-object JSON) returns `{"error": f"{type(exc).__name__}: {exc}"}` with `logger.error`.
- **PATTERN**: error handling from `tools/lookup_product.py:64-102`; module style from `karen_whisperer/signals.py`.
- **IMPORTS**: `os`, `logging`, `typing.Any`, `httpx`. Must not import the conversation app.
- **GOTCHA**: The `transport` parameter exists so tests and the retrieval eval can inject `httpx.MockTransport`.
- **VALIDATE**: add cases to `tests/test_retail_tools.py` for success, connect error, timeout, 500 and
  non-JSON, then `PY -m pytest -q tests/test_retail_tools.py`
- **SATISFIES**: AC 1, AC 2

### 4. REFACTOR `tools/lookup_product.py`, `tools/get_active_promos.py`, `tools/get_store_info.py`

- **IMPLEMENT**: Replace each inline HTTP block with `await get_json(...)`. If the result has `error`, return
  the tool's failure shape with that `error` and the existing customer-safe `message`. Keep the success
  shapes exactly (`found`, `product_count`, `products`, `search_time_ms`, `cache_hit`; `has_promos`,
  `promo_count`, `promos`). Remove module-level `RETAIL_API_URL` / `_TIMEOUT`. In `get_store_info` remove the
  invented `"hours": "We're open 24/7"`. Bring the files to the house style (modern typing, one-line
  docstrings, import order).
- **GOTCHA**: Tool files are loaded by path: absolute import `from karen_whisperer.retail_api import get_json`.
- **GOTCHA**: The task-2 tests patch `httpx.AsyncClient` in the tool modules; repoint them to patch
  `karen_whisperer.retail_api.httpx.AsyncClient` (or a module-level transport hook). Assertions must not change.
- **GOTCHA**: Clamp `max_results` to 1-20 and `limit` to 1-10 before the call; the backend rejects values
  outside those ranges with a 422, and a model can ask for 0 or 50.
- **VALIDATE**: `PY -m pytest -q tests/test_retail_tools.py tests/test_profile_and_tools.py && PY scripts/verify_tools.py`
- **SATISFIES**: AC 1, AC 2

### 5. UPDATE `karen_whisperer/signals.py`, then REFACTOR the two signal tools

- **IMPLEMENT** (`signals.py`):
  - `utc_now() -> datetime` (aware) and `parse_timestamp(value: str) -> datetime` that treats a naive value as UTC.
  - `save_signals` writes to a temp file in the same directory and `os.replace`s it, and **lets errors
    propagate**. `load_signals` keeps returning `[]` for a missing file but raises on an unreadable one
    (returning `[]` and then saving would wipe the file).
  - Move escalation persistence here too: `escalation_file()`, `append_escalation(entry)`, with
    `encoding="utf-8"` and the same atomic write.
- **IMPLEMENT** (tools): wrap each `__call__` body in `try` / `except Exception as exc` returning
  `{"error": f"{type(exc).__name__}: {exc}"}` plus `success: False` for the recorder. In
  `check_signal_aggregates`, skip malformed rows (`.get` with defaults, `parse_timestamp` in a `try`) instead
  of failing the whole call, and reject `window_hours <= 0` with an error. Replace `datetime.utcnow()`.
- **GOTCHA**: `signals.json` on disk holds naive ISO timestamps from before this change; comparing naive with
  aware raises `TypeError`. `parse_timestamp` is the only place that reads them.
- **VALIDATE**: add tests: an unwritable data dir makes the recorder return `error`; a malformed row is
  skipped; a naive stored timestamp still counts. `PY -m pytest -q tests/test_signal_tools.py -W error::DeprecationWarning`
- **SATISFIES**: AC 2

### 6. REFACTOR `karen_whisperer/tools/escalate_to_slack.py`

- **IMPLEMENT**: The empty-evidence return gains `"error": "evidence_required"`. Type `recommendation: str | None = None`.
  Use `signals.append_escalation` and `signals.utc_now`. `_log_escalation_locally` keeps returning
  `success: True` with `fallback: "local_logging"` (an escalation saved locally is not a failure), but if the
  local write itself fails the tool returns `{"success": False, "error": ...}`. Remove the placeholder-free
  f-string. House style throughout. Keep the retry policy unchanged.
- **GOTCHA**: `tests/test_profile_and_tools.py:60-71` asserts `result["fallback"] == "local_logging"` and reads
  `escalations.json`; keep both true. `scripts/check_slack.py` imports `SlackEscalationTool` by name.
- **VALIDATE**: add tests for empty evidence, a 404 webhook (falls back locally, no retry), and a 500 webhook
  (retries then falls back) using a patched `_send_to_slack` or `httpx.MockTransport`; make the retry wait
  zero in tests (`SlackEscalationTool._send_to_slack.retry.wait = wait_none()`).
  `PY -m pytest -q tests/test_profile_and_tools.py tests/test_signal_tools.py`
- **SATISFIES**: AC 2

### 7. CREATE `karen_whisperer/policy/banned_phrases.py`; REMOVE `policy/response_generator.py`

- **IMPLEMENT**: `BANNED_PHRASES` (same four, from `docs/PRD.md` section 9),
  `find_banned_phrases(text: str) -> list[str]`, `count_sentences(text: str) -> int` (the rule now inline at
  `interaction_logger.py:68-69`), `MAX_SENTENCES = 2`. Update `tracing.py:31,193-195` and
  `interaction_logger.py` to use them. Delete `response_generator.py`.
- **GOTCHA**: `find_banned_phrases` must normalise the curly apostrophe (`’` → `'`) before matching;
  transcripts from the voice backend can contain it and `"that's not my fault"` would be missed.
- **GOTCHA**: `tests/test_tracing.py:71` expects `banned_phrases_present == ["calm down"]`; order follows `BANNED_PHRASES`.
- **VALIDATE**: `PY -m pytest -q tests/test_tracing.py && ! grep -rn "response_generator\|generate_response" karen_whisperer evals scripts tests`
- **SATISFIES**: AC 1, AC 3

### 8. CREATE `karen_whisperer/policy/matching.py` and `karen_whisperer/policy/pipeline.py`

- **IMPLEMENT** (`matching.py`): `contains_any(text: str, phrases: Sequence[str]) -> bool`. **In this task it
  keeps substring semantics** (`phrase in text.lower()`), so the baseline cannot move; task 13 changes it.
  Both classifiers import it and drop their private `_contains_any`.
- **IMPLEMENT** (`pipeline.py`): `@dataclass(frozen=True) class PolicyOutcome` with `intent: IntentResult`,
  `tone: ToneResult`, `decision: PolicyDecision`; `evaluate_transcript(transcript: str) -> PolicyOutcome`.
- **IMPLEMENT** (`policy_engine.py`): remove the `compliance_sensitive` parameter; move the
  `intent == "compliance_sensitive"` check up to where the flag was tested (second, after `manager_request`);
  delete the later duplicate branch and the redundant `tone == "confused"` branch. Fix the docstring placement
  in all three policy modules.
- **IMPLEMENT**: `tracing.build_record` (170-189) uses `evaluate_transcript`.
- **GOTCHA**: Branch order in `decide_policy` is behaviour. After the edit the order must be: manager request,
  compliance-sensitive intent, hostile tone, low confidence, then the intent-specific rules.
- **VALIDATE**: `PY -m pytest -q` (the baseline test and `test_tracing` must pass unchanged)
- **SATISFIES**: AC 1, AC 3

### 9. CREATE `karen_whisperer/evaluation/datasets.py` and `classifier_eval.py`; slim `evals/run_local.py`

- **IMPLEMENT** (`datasets.py`): `EVALS_DIR` (repo `evals/`, resolved from `karen_whisperer.paths.REPO_ROOT`),
  `@dataclass class ClassifierScenario` (the fields of today's `EvalScenario` plus `split: str = "dev"`),
  `load_classifier_scenarios(path: Path | None = None) -> list[ClassifierScenario]`.
- **IMPLEMENT** (`classifier_eval.py`): move `evaluate_scenarios` here, using `evaluate_transcript`. No label
  leakage. Same output structure as today (`metrics`, `details` with the same keys) so the baseline compares.
- **IMPLEMENT** (`evals/run_local.py`): argparse + call + write + print only. Delete
  `maybe_log_eval_to_langsmith` and the `--langsmith` flag. Add `--write-baseline` (writes
  `evals/baseline_results.json`) and exit non-zero when a threshold in `evals/thresholds.json` is missed
  (thresholds arrive in task 25; until then no gating).
- **IMPLEMENT** (`tests/test_migration_baseline.py`): import from `karen_whisperer.evaluation` instead of the
  `sys.path` hack. Keep the file name (`AGENTS.md` refers to it).
- **GOTCHA**: `evals/` only exists in a source checkout. `datasets.py` must raise a clear error, not crash on
  import, when the directory is missing (installed wheel).
- **VALIDATE**: `PY -m pytest -q tests/test_migration_baseline.py && PY evals/run_local.py && git diff --stat -- evals/baseline_results.json` (no diff; the file is untracked, so instead compare with `PY -c "import json;a=json.load(open('evals/results.json'));b=json.load(open('evals/baseline_results.json'));assert a==b"`)
- **SATISFIES**: AC 1, AC 3, AC 4

### 10. CREATE `karen_whisperer/langsmith_client.py`; use it everywhere

- **IMPLEMENT**: `langsmith_api_key() -> str | None` (checks `LANGSMITH_API_KEY` then `LANGCHAIN_API_KEY`,
  stripped), `build_client() -> Any` (imports `langsmith` lazily; raises `RuntimeError` with a one-line fix
  when the key or the package is missing), `DEFAULT_PROJECT = "karen_whisperer"`, `project_name() -> str`.
  Replace the lookups in `tracing.py:223-231`, `evals/run_langsmith.py`, `evals/review_feedback.py`,
  `scripts/verify_langsmith.py`. Keep the env aliasing in `environment.load_env_files` (the LangSmith SDK
  itself reads `LANGCHAIN_API_KEY`).
- **IMPLEMENT** (`evals/run_langsmith.py`): delete `aggregate_summary`; use `load_classifier_scenarios` and
  `evaluate_transcript`; remove `compliance_sensitive` from example inputs.
- **GOTCHA**: A dataset named `karen_whisperer_scenarios` may already exist in LangSmith with the leaked input
  field. The script's existing `--reset-dataset` flag handles it; mention that in its docstring.
- **GOTCHA**: `tests/test_tracing.py:102` passes `LangSmithTurnExporter(client=client, ...)`; injection must still work.
- **VALIDATE**: `PY -m pytest -q && ! grep -rn "LANGCHAIN_API_KEY" karen_whisperer evals scripts | grep -v "langsmith_client.py\|environment.py"`
- **SATISFIES**: AC 3

### 11. REFACTOR for lint and types across the repo

- **IMPLEMENT**: `PY -m ruff format .` then `PY -m ruff check . --fix`, then fix what remains by hand
  (docstrings on the older modules, `Dict`/`Optional` → builtins). Then `PY -m mypy` and fix our own code.
- **GOTCHA**: Review the formatter's diff on the newer modules; if it rewrites them heavily the config is
  wrong (go back to task 1), not the files.
- **GOTCHA**: Do not add blanket `# type: ignore`. `main.py:20` already carries a justified one for the
  untyped upstream base class. `warn_unused_ignores` will flag stale ones.
- **GOTCHA**: `evals/review_feedback.py` is 300 lines of untyped script; type it minimally (function
  signatures) rather than excluding it.
- **VALIDATE**: `PY -m ruff check . && PY -m ruff format --check . && PY -m mypy && PY -m pytest -q && PY scripts/verify_tools.py`
- **SATISFIES**: AC 6

### 12. VALIDATE platform structure

- **IMPLEMENT**: Nothing to write. Confirm the refactor kept the app installable.
- **VALIDATE**: `.venv/Scripts/reachy-mini-app-assistant.exe check .` (as `AGENTS.md` asks)
- **SATISFIES**: AC 1

### Phase 3

### 13. UPDATE `evals/scenarios.json` — expand first, before touching the classifiers

- **IMPLEMENT**: Grow to about 40 scenarios. Keep the existing 10 ids and texts. Add a `"split"` field:
  `"dev"` for the 10 originals and about 15 new ones, `"holdout"` for about 15 more. Cover every intent with
  at least 4 scenarios and every tone with at least 5. Write them as **speech-to-text output**: no `!`,
  sparse punctuation, numbers as words. Include the known traps as explicit cases: "I have an issue with my
  receipt" (must not be hostile via `sue`), "where is the lawn care stuff" (must not be compliance via `law`),
  a plain product question (must be neutral, not confused), an angry line without `!`.
- **GOTCHA**: Write the holdout scenarios and their labels **now** and do not look at holdout failures while
  tuning in task 14. That is the only protection against fitting rules to the test.
- **GOTCHA**: Labels follow `docs/PRD.md` sections 5.1-5.3 and section 9 (mandatory escalation: manager
  request, safety, harassment, compliance-sensitive).
- **VALIDATE**: `PY -c "import json,collections;s=json.load(open('evals/scenarios.json'));print(len(s),collections.Counter(x['split'] for x in s),collections.Counter(x['expected_intent'] for x in s),collections.Counter(x['expected_tone'] for x in s))"`
- **SATISFIES**: AC 4

### 14. UPDATE `policy/matching.py`, `intent_classifier.py`, `tone_classifier.py`; CREATE `tests/test_classifiers.py`

- **IMPLEMENT** (`matching.py`): compile each phrase to
  `(?<!\w)<escaped phrase>(?:e?s)?(?!\w)` (case-insensitive, apostrophes normalised), cached with
  `functools.lru_cache`. This keeps "prices", "managers", "laws" matching while "issue" no longer matches
  `sue` and "lawn" no longer matches `law`.
- **IMPLEMENT** (`tone_classifier.py`): remove both punctuation rules (`"!"` and `endswith("?")`). Split the
  negative list into `ANGRY_KEYWORDS` and `FRUSTRATED_KEYWORDS` by wording, not punctuation. Add phrase-based
  confused cues ("first time", "where do i start", "why do i have to", ...).
- **IMPLEMENT** (`intent_classifier.py`): add the missing product phrasings ("where do you keep", "which
  aisle", "how much is", ...). Keep the precedence order unless a dev scenario proves it wrong, and say so.
- **IMPLEMENT** (`classifier_eval.py`): report metrics overall and per split.
- **IMPLEMENT** (`tests/test_classifiers.py`): the four named traps from task 13 as unit tests, plus
  `contains_any` cases (plural, apostrophe, substring-not-word).
- **GOTCHA**: Tune on `dev` only. If holdout intent accuracy is below 90% after tuning, report the number as
  it is; do not move scenarios between splits.
- **GOTCHA**: The mandatory-escalation rule in `interaction_logger.auto_scores` (lines 57-58) keys off intent
  and tone names; do not rename any.
- **VALIDATE**: `PY -m pytest -q tests/test_classifiers.py && PY evals/run_local.py`
- **SATISFIES**: AC 4

### 15. UPDATE `evals/baseline_results.json` and `tests/test_migration_baseline.py`

- **IMPLEMENT**: `PY evals/run_local.py --write-baseline`. Update the test's docstring: the baseline is now
  the post-fix behaviour, regenerated on purpose on this date. Record old and new numbers (overall, dev,
  holdout) in `plan.md` and in the hand-back message, as `AGENTS.md` requires.
- **VALIDATE**: `PY -m pytest -q`
- **SATISFIES**: AC 4

### Phase 4

### 16. CREATE `scripts/check_realtime_session.py` (the spike) — run it before building further

- **IMPLEMENT**: A script that answers one question: can a text session be opened and does a tool call come
  back, with no robot code running. Steps: `configure()`; set `REACHY_MINI_MEMORY_ENABLED=0` before importing
  upstream; build the client by calling `HuggingFaceRealtimeHandler._build_realtime_client` unbound on a
  stand-in whose `deps.reachy_mini.client.get_status` raises `ConnectionError` (so no `hardware_id` is sent);
  `client.realtime.connect(extra_query=...)`; `session.update` with the config from `_get_session_config`
  unbound on the same stand-in; send "Do you have windshield washer fluid?" as `input_text`; `response.create`;
  print every event type until `response.done`, and the name and arguments of any function call. Flags:
  `--robot` builds a real `ReachyMini()` for the stand-in's `deps.reachy_mini` so the real hardware id is sent.
- **PATTERN**: `scripts/verify_tools.py` for structure; upstream `say()` at `huggingface_realtime.py:951-971`.
- **GOTCHA**: Needs `hf auth login` or `HF_TOKEN` (see `plan.md`: not yet done on this machine). If no token
  is available, stop and ask the user; do not invent one.
- **GOTCHA**: This is exploratory code inside `scripts/`; task 17 moves the upstream access into
  `upstream_hooks.py`, after which this script must import it from there.
- **DECISION TREE** (record the outcome in `plan.md`):
  1. Works without a hardware id → the harness needs no robot. Continue.
  2. Refused without, works with `--robot` → the harness takes an optional `--robot` flag and the live evals
     need the daemon running (robot on USB, Reachy Mini Control open). Continue.
  3. Refused both ways, or text input is ignored → **stop and ask the user**. The only remaining routes are
     a self-hosted speech-to-speech server (`HF_REALTIME_CONNECTION_MODE=local`) or a stand-in model, and the
     user chose against a stand-in.
- **VALIDATE**: `PY scripts/check_realtime_session.py` prints a `response.function_call_arguments.done` event
  or a reply transcript, and exits 0.
- **SATISFIES**: AC 7

### 17. UPDATE `karen_whisperer/upstream_hooks.py`; UPDATE `tests/test_upstream_hooks.py`

- **IMPLEMENT**: Add, with the module docstring extended to list them:
  - `class _SessionStandIn` — supplies only what the two upstream methods read: `instance_path`,
    `get_current_voice()`, `deps.reachy_mini.client.get_status(...)`, `_realtime_connect_query`.
  - `async def open_realtime_client(reachy_mini: Any | None = None) -> tuple[Any, dict[str, str]]` — returns
    the `AsyncOpenAI` client and the connect query.
  - `def realtime_session_config(instance_path: Path, tool_specs: list[Any] | None = None) -> dict[str, Any]`
    — the exact session config the robot sends (prompt, tools, voice, audio formats).
  - `def tool_needs_response(name: str) -> bool` — `True` for unknown tools, mirroring
    `huggingface_realtime.py:1222-1226`.
- **IMPLEMENT** (tests): guard the two new upstream signatures the way lines 31-39 guard the existing ones
  (`_build_realtime_client` parameters `["self"]`, `_get_session_config` parameters `["self", "tool_specs"]`),
  and assert `realtime_session_config(tmp_path)` contains the retail prompt and a tool named `lookup_product`.
- **GOTCHA**: Voice: use `prompts.get_session_voice(...)` with the same default upstream uses, so the
  stand-in's `get_current_voice()` matches the robot.
- **GOTCHA**: `initialize_tools(instance_path=...)` is cached by a signature that includes the instance path;
  pass the same path to it and to the session config.
- **VALIDATE**: `PY -m pytest -q tests/test_upstream_hooks.py`
- **SATISFIES**: AC 7

### 18. CREATE `karen_whisperer/evaluation/harness.py`; CREATE `tests/test_eval_harness.py`

- **IMPLEMENT**:
  - `@dataclass class ToolCallRecord`: `name`, `arguments: dict`, `result: dict`, `round: int`.
  - `@dataclass class TurnResult`: `user_text`, `tool_calls: list[ToolCallRecord]`, `reply: str`,
    `latency_ms: int | None` (send → first audio or transcript delta), `server_latency: dict | None` (the
    `speech_to_speech.turn_latency` metadata when present), `error: str | None`.
  - `class ToolExecutor(Protocol)`: `async def run(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]`.
  - `class ScriptedTools`: results from a `dict[str, dict | list[dict]]` (a list is consumed one per call);
    unknown tools return `{"status": "ok"}`.
  - `class LiveRetailTools`: runs our six retail tools through `core_tools.get_tools()[name](None, **arguments)`
    inside a temp `KAREN_WHISPERER_DATA_DIR` and with `SLACK_WEBHOOK_URL` removed; every other tool (robot
    movement, camera, remote MCP tools) returns `{"status": "ok"}` without running. Optional per-scenario
    overrides layer `ScriptedTools` on top (for example scripted `lookup_product`, live signal tools).
  - `class RealtimeSession` (async context manager): opens the connection through `upstream_hooks`, sends
    `session.update`, and exposes `async def send(self, text: str) -> TurnResult`. `send` creates the
    `input_text` item, calls `response.create`, then loops over events: collect
    `response.function_call_arguments.done` (parse arguments with `json.loads`, bad JSON → `{}`), collect
    `response.output_audio_transcript.done` text, ignore audio deltas; on `response.done`, if the response
    contained tool calls, run them through the executor, send one `function_call_output` per call
    (`output=json.dumps(result)`), and send `response.create` when any call errored or
    `upstream_hooks.tool_needs_response(name)`; stop when a `response.done` arrives with no pending tool
    calls. Bounded by `max_rounds` (default 6) and `timeout_s` (default 45); exceeding either sets `error`.
  - `async def run_conversation(lines: list[str], tools: ToolExecutor, ...) -> list[TurnResult]` — one fresh
    session per scenario.
  - The connection is injected (`connect: Callable[..., AsyncContextManager]`) so tests pass a fake.
- **PATTERN**: event handling in `huggingface_realtime.py:1459-1494`, result submission at 1147-1153,
  follow-up rule at 1219-1232.
- **IMPORTS**: upstream only through `karen_whisperer.upstream_hooks` and the public `core_tools` functions.
- **GOTCHA**: Always set `KAREN_WHISPERER_DATA_DIR` to a temp dir and unset `SLACK_WEBHOOK_URL` for the
  duration of a live run, and restore them afterwards. A live eval must never post to the real Slack channel
  or write to the user's `data/`.
- **GOTCHA**: The session uses server VAD and audio output. The harness sends no audio and discards audio
  deltas; do not try to switch the session to text-only output, the hosted server may reject it and the
  config would no longer match the robot.
- **GOTCHA**: An `error` event must end the turn with `TurnResult.error` set, not hang until the timeout.
- **GOTCHA**: The tool list sent to the model includes `task_status`, `task_cancel` and possibly remote MCP
  tools. `LiveRetailTools` must not execute anything outside our six.
- **IMPLEMENT** (tests): a `FakeConnection` that replays scripted event sequences and records what was sent.
  Cover: no tool call; one tool call then a spoken reply; two parallel calls in one response answered with
  two outputs and one `response.create`; a `needs_response=False` tool with no follow-up; bad argument JSON;
  an `error` event; `max_rounds` exceeded; `LiveRetailTools` never executes a robot tool.
- **VALIDATE**: `PY -m pytest -q tests/test_eval_harness.py`
- **SATISFIES**: AC 7

### 19. CREATE `karen_whisperer/evaluation/scorers.py`; CREATE `tests/test_eval_scorers.py`

- **IMPLEMENT**: Pure functions, each returning `Score(key: str, passed: bool | None, detail: str)`:
  - `tools_called(turns, must_call, must_not_call, any_of)`.
  - `tool_order(turns, sequence)` — `sequence` must appear as an ordered subsequence of the calls.
  - `argument_checks(turns, checks)` — per tool: `contains` (case-insensitive substring of a string argument),
    `equals`, `one_of`, `non_empty`.
  - `max_tool_calls(turns, limit)`.
  - `no_banned_phrases(reply)` and `reply_length_ok(reply)` using `policy/banned_phrases.py`.
  - `numbers_grounded(reply, tool_results)` — every price-like number written in digits in the reply appears
    in a tool result; returns `passed=None` when the reply has no digits (voice transcripts often spell
    numbers out; the judge covers that case).
  - `abstains_when_not_found(reply, tool_results)` — when every lookup returned `found: False` or an error,
    the reply must not contain an aisle/location or a price pattern.
  - Retrieval: `hit_at_k(returned_skus, expected_skus, k)`, `reciprocal_rank(returned_skus, expected_skus)`.
- **GOTCHA**: `passed=None` means "not evaluable" and is excluded from pass rates, the same convention the
  LangSmith evaluators use (`score: None`, `evals/run_langsmith.py` `intent_match`).
- **GOTCHA**: No network and no upstream import in this module.
- **VALIDATE**: `PY -m pytest -q tests/test_eval_scorers.py`
- **SATISFIES**: AC 8, AC 9, AC 10

### 20. CREATE `karen_whisperer/evaluation/judge.py`; CREATE `tests/test_eval_judge.py`

- **IMPLEMENT**:
  - `JUDGE_MODEL_ENV = "KAREN_JUDGE_MODEL"`, default `"claude-opus-5-5"`.
  - `class GroundednessVerdict(pydantic.BaseModel)`: `grounded: bool`, `unsupported_claims: list[str]`,
    `answers_question: bool`, `tone_appropriate: bool`, `reasoning: str`.
  - `class ClaudeJudge`: `__init__(client: Any = None, model: str | None = None)`;
    `judge(question, tool_results, reply) -> GroundednessVerdict | None`. Uses
    `client.messages.parse(model=..., max_tokens=16000, system=<rubric>, messages=[...], output_format=GroundednessVerdict)`
    and returns `response.parsed_output`. Returns `None` (and logs why) when `response.stop_reason == "refusal"`.
  - `build_judge() -> ClaudeJudge | None`: returns `None` when `anthropic` is not installed; otherwise
    constructs `anthropic.Anthropic()` (which resolves `ANTHROPIC_API_KEY` or an `ant auth login` profile).
    The first failed call with `anthropic.AuthenticationError` disables the judge for the rest of the run.
  - The rubric states: a claim is grounded only if it is in the tool results; general pleasantries are not
    claims; a spelled-out price ("six ninety-nine") equals `6.99`; saying "I can't look that up" when tools
    failed is grounded.
- **PATTERN**: lazy optional import and client injection, as `tracing.LangSmithTurnExporter._resolve_client`.
- **GOTCHA**: Do not send `temperature`, `thinking` budgets or a forced `tool_choice`; current Claude models
  reject them. Catch `anthropic.RateLimitError`, `anthropic.APIStatusError`, `anthropic.APIConnectionError`
  separately and return `None` for that case rather than failing the whole eval.
- **GOTCHA**: Judge results are advisory in the first run. A scenario's pass/fail uses deterministic scorers
  plus `grounded` only when the judge returned a verdict; a skipped judge is reported as skipped, never as a pass.
- **IMPLEMENT** (tests): a fake client whose `messages.parse` returns an object with `parsed_output` and
  `stop_reason`; cover verdict returned, refusal, missing package (`build_judge` returns `None`).
- **VALIDATE**: `PY -m pytest -q tests/test_eval_judge.py`
- **SATISFIES**: AC 10

### 21. CREATE `karen_whisperer/evaluation/report.py`

- **IMPLEMENT**: `SuiteReport` (suite name, started/finished, runtime context from
  `upstream_hooks.describe_runtime()` — profile, prompt version hash, tools offered, backend — per-scenario
  results with every score, aggregate metrics). `write(report) -> Path` writes
  `evals/results/<suite>-<UTC timestamp>.json` and `evals/results/<suite>-latest.json`. `print_summary`.
  `check_thresholds(report, thresholds) -> list[str]` returns the misses; a threshold of `null` means
  report-only. Aggregates: scenario pass rate (a scenario passes when every non-`None` score passes), per-key
  pass rates, median and p90 `latency_ms`, count of harness errors (reported separately, **not** counted as
  model failures, but any harness error makes the run exit non-zero).
- **GOTCHA**: `report.py` must not import upstream; the runner passes the runtime context in.
- **VALIDATE**: unit tests in `tests/test_eval_scorers.py` for aggregation and thresholds:
  `PY -m pytest -q tests/test_eval_scorers.py`
- **SATISFIES**: AC 11

### Phase 5

### 22. CREATE the datasets and their loaders; CREATE `tests/test_eval_datasets.py`

- **IMPLEMENT** (`evals/datasets/tool_selection.json`, about 30 cases): one customer line each.

  ```json
  {"id": "ts_product_001", "user": "where do you keep the windshield washer fluid",
   "must_call": ["lookup_product"], "must_not_call": ["escalate_to_slack"],
   "arguments": {"lookup_product": {"query": {"contains_any": ["washer", "windshield"]}}},
   "tools": {"lookup_product": {"found": true, "product_count": 1, "products": [{"sku": "FUEL-WASH-007",
     "name": "Rain-X Windshield Washer Fluid", "location": "Aisle 1 - Auto", "price": 6.99}]}}}
  ```

  Cover: product location, price, availability (in and out of catalog); deals (`get_active_promos`); hours
  and "what do you sell" (`get_store_info`); small talk and a greeting (no retail tool); a request to dance
  (`dance`, no retail tool); "what is this" holding something up (`camera`); a single complaint (must not
  `escalate_to_slack`); Spanish product question.
- **IMPLEMENT** (`evals/datasets/agentic.json`, about 12 cases): multi-step, with seeded state.

  ```json
  {"id": "ag_demand_escalates", "seed_signals": {"entity": "oat milk", "count": 26, "resolved": false,
     "sentiment": "neutral", "confidence": 0.8, "hours_ago_max": 20},
   "turns": ["do you have oat milk"],
   "tools": {"lookup_product": {"found": false, "message": "No products found matching 'oat milk'.", "products": []}},
   "live_tools": ["record_interaction_signal", "check_signal_aggregates", "escalate_to_slack"],
   "order": ["lookup_product", "record_interaction_signal", "check_signal_aggregates", "escalate_to_slack"],
   "arguments": {"escalate_to_slack": {"signal_type": {"equals": "demand"}, "evidence": {"non_empty": true}}},
   "max_tool_calls": 8}
  ```

  Cover: demand escalation above the guideline; **no** escalation with 2 prior signals; confusion pattern
  (15+ with more than half unresolved); risk pattern (negative sentiment); a signal is recorded after a
  resolved product question; product lookup followed by a promo check for the returned SKU; recovery when
  `lookup_product` returns `service_unavailable` (apologise, no invented answer, record unresolved); a
  three-turn conversation where the second turn refers back ("how much is it").
- **IMPLEMENT** (`evals/datasets/retrieval.json`, about 30 queries): `{"id", "query", "expected_skus": [...],
  "k": 3}` built from `reachy_edge/data/sample_products.py`. Mix exact names, SKUs, category words, customer
  paraphrases ("something to keep me awake" → `SNACK-REDBULL-402`, `SNACK-5HOUR-008`, `SNACK-COFFEE-301`),
  and five queries with `expected_skus: []` for things the store does not carry.
- **IMPLEMENT** (`evals/datasets/groundedness.json`, about 15 cases): a question, the tool results to serve
  (scripted, taken from real backend responses), and `facts` the answer should contain. Include not-found and
  backend-down cases, and one where two products are returned with different prices.
- **IMPLEMENT** (`datasets.py`): a dataclass and loader per file, validating ids are unique, tool names exist
  in the profile's `default_tools` (read `profile.md` front matter with `tomllib`, no upstream import), and
  every check key is one the scorers implement.
- **GOTCHA**: The expected behaviour comes from `profile.md` and the tool descriptions. Where the prompt is
  silent (it never says to check promos after a lookup), mark the check `"advisory": true` so it is reported
  but does not fail the scenario. Do not encode wishes the prompt does not state as hard failures.
- **GOTCHA**: `seed_signals` timestamps must be generated relative to "now" at run time, not stored.
- **VALIDATE**: `PY -m pytest -q tests/test_eval_datasets.py`
- **SATISFIES**: AC 8, AC 9, AC 10

### 23. CREATE `evals/run_retrieval.py`

- **IMPLEMENT**: For each query call `retail_api.get_json("/api/products/search", {"q": query, "limit": k})`;
  compute hit@1, hit@k, MRR, and for empty-expectation queries the rate of returning nothing. Report through
  `report.py`. Exit 2 with a clear message when `/health` on the backend is unreachable.
- **GOTCHA**: The backend caches by query (L1); results are stable across runs, which is fine here.
- **GOTCHA**: Failures here are **findings about the other repo**. List the failing queries in the report;
  do not edit the backend, and do not weaken the golden set to make it pass.
- **VALIDATE**: start the backend (`.\start_backend.ps1` in `C:\code\reachy_mini_retail_assistant`), then
  `PY evals/run_retrieval.py`; with the backend stopped the script exits 2.
- **SATISFIES**: AC 10

### 24. CREATE `evals/run_tool_selection.py`, `evals/run_agentic.py`, `evals/run_groundedness.py`, `evals/run_all.py`

- **IMPLEMENT**: Each runner: `configure()`, set `REACHY_MINI_MEMORY_ENABLED=0`, import the harness, load the
  dataset, run each scenario in a fresh session (sequentially), score, report. Common flags: `--only <id>`,
  `--repeat N` (default 1; a scenario's pass rate is the mean over repeats), `--robot` (only if the spike
  chose branch 2), `--no-judge`, `--output`. `run_agentic.py` seeds `signals.json` in the temp data dir before
  each scenario. `run_groundedness.py` calls the judge when available. `run_all.py` runs retrieval, tool
  selection, agentic and groundedness in that order and exits with the worst code.
- **PATTERN**: `scripts/verify_tools.py` (configure, then import); `evals/run_local.py` argparse style.
- **GOTCHA**: One session per scenario; never reuse a session across scenarios (conversation context would
  leak between cases).
- **GOTCHA**: The model is non-deterministic and chosen server-side. Every report records the date, the
  prompt hash and the backend description so runs can be compared; never compare pass rates across different
  prompt hashes without saying so.
- **GOTCHA**: Exit codes: 0 all thresholds met; 1 a threshold missed; 2 the eval could not run (no token, no
  backend, harness errors).
- **VALIDATE**: `PY evals/run_tool_selection.py --only ts_product_001` produces a report with one scenario and
  the recorded tool calls; then run each suite in full once.
- **SATISFIES**: AC 8, AC 9, AC 10, AC 11

### 25. CREATE `evals/thresholds.json`; record the first baselines

- **IMPLEMENT**:

  ```json
  {
    "classifier": {"intent_accuracy": 0.90, "escalation_precision": 0.90},
    "agentic": {"scenario_pass_rate": 0.85, "median_latency_ms": 2000},
    "groundedness": {"scenario_pass_rate": 0.85, "banned_phrase_pass_rate": 1.0, "median_latency_ms": 2000},
    "tool_selection": {"scenario_pass_rate": null},
    "retrieval": {"hit_at_3": null}
  }
  ```

  Run every suite with `--repeat 3`. Put the measured numbers in `plan.md`. Propose (do not set) the
  `tool_selection` and `retrieval` thresholds from those numbers and ask the user to confirm them.
- **GOTCHA**: Expect red on the first run; the prompt was written for another model and never names three of
  the tools. A failing threshold is the eval doing its job. Do not lower PRD thresholds and do not edit
  `profile.md` in this plan; report the failures and the patterns behind them.
- **GOTCHA**: Latency measured from typed text excludes speech-to-text, so it under-states what a customer
  experiences. Say so next to the number.
- **VALIDATE**: `PY evals/run_all.py --repeat 3; echo "exit=$?"` and `ls evals/results/`
- **SATISFIES**: AC 11

### Phase 6

### 26. UPDATE `README.md`, `plan.md`, `AGENTS.md`, `.env.example`, `.gitignore`

- **IMPLEMENT**:
  - `README.md`: the "What is in here" table (new modules, `evaluation/`), a rewritten Evals section (the five
    commands, what each needs running, how to read a report, exit codes), setup line for the `evals` extra.
  - `plan.md`: mark issues 2 and 3 closed, record old → new classifier numbers, the spike outcome, the first
    live baselines, the proposed thresholds, and the retail-backend findings (retrieval misses, the two promo
    SKUs that match no product).
  - `AGENTS.md`: add `ruff check .`, `ruff format --check .` and `mypy` to "Before handing work back"; one
    line that live evals must run in a temp data dir with Slack unset; keep it short.
  - `.env.example`: `ANTHROPIC_API_KEY=` and `KAREN_JUDGE_MODEL=` under a new "Evals (optional)" heading.
  - `.gitignore`: replace `evals/results*.json` with `evals/results/` and `evals/results.json`.
- **GOTCHA**: The README front matter (lines 1-12) is platform structure; leave it byte-identical.
- **VALIDATE**: `.venv/Scripts/reachy-mini-app-assistant.exe check . && git status --short | grep -c "evals/results" ; true`
- **SATISFIES**: AC 12

### 27. VALIDATE everything

- **VALIDATE**: run every command in VALIDATION COMMANDS below, in order.
- **SATISFIES**: all

---

## TESTING STRATEGY

Framework: pytest, plain functions, `asyncio.run` for async, fakes for every network boundary. No test may
need the robot, the daemon, the retail backend, Slack, LangSmith, Hugging Face or Anthropic.

### Unit Tests

- `retail_api.get_json`: success, connect error, timeout, HTTP 500, invalid JSON.
- Each tool: success shapes unchanged; every failure path returns `error`.
- `signals`: atomic write, naive-timestamp compatibility, propagation of write errors.
- `policy/matching.contains_any`, the classifiers' named traps, `decide_policy` branch order.
- `banned_phrases`: curly apostrophes, sentence counting.
- `evaluation/scorers`, `evaluation/report` aggregation and thresholds, `evaluation/datasets` validation,
  `evaluation/judge` with a fake client.

### Integration Tests

- `tests/test_eval_harness.py`: the full send → tool call → result → follow-up loop against a fake
  connection.
- `tests/test_upstream_hooks.py`: upstream signatures and the real session config built from the real profile.
- `tests/test_migration_baseline.py`: the whole classifier pipeline against the pinned baseline.
- `tests/test_profile_and_tools.py`: profile and tools through upstream's loader (existing).

### Live evals (manual, not pytest)

`evals/run_retrieval.py` (needs the backend), `run_tool_selection.py`, `run_agentic.py`,
`run_groundedness.py` (need a Hugging Face token; groundedness optionally Anthropic credentials).

### Edge Cases

- Backend down, slow, returning 422 for an out-of-range limit, returning non-JSON.
- `signals.json` missing, corrupt, holding naive timestamps, holding a row without `entity`.
- Model emits invalid JSON arguments, calls an unknown tool, calls several tools in one response, never stops
  calling tools (round cap), emits an `error` event, or says nothing.
- Reply with spelled-out prices (deterministic number check not evaluable → judge).
- Judge unavailable, refusing, rate-limited.
- Live run interrupted midway: environment variables restored, temp data dir removed.
- Transcript with curly apostrophes or mixed case in banned-phrase and classifier matching.

---

## VALIDATION COMMANDS

Execute every command. `PY` is `.venv/Scripts/python.exe`.

### Level 1: Syntax & Style

```bash
.venv/Scripts/python.exe -m ruff check .
.venv/Scripts/python.exe -m ruff format --check .
.venv/Scripts/python.exe -m mypy
```

### Level 2: Unit Tests

```bash
.venv/Scripts/python.exe -m pytest -q -W error::DeprecationWarning
```

### Level 3: Integration Tests

```bash
.venv/Scripts/python.exe scripts/verify_tools.py
.venv/Scripts/reachy-mini-app-assistant.exe check .
.venv/Scripts/python.exe evals/run_local.py
```

### Level 4: Manual Validation

```bash
# 1. Spike: a text session opens and a tool call comes back (needs hf auth login or HF_TOKEN)
.venv/Scripts/python.exe scripts/check_realtime_session.py

# 2. Retrieval (start the backend first: .\start_backend.ps1 in C:\code\reachy_mini_retail_assistant)
.venv/Scripts/python.exe evals/run_retrieval.py

# 3. Live suites
.venv/Scripts/python.exe evals/run_tool_selection.py --only ts_product_001
.venv/Scripts/python.exe evals/run_all.py --repeat 3

# 4. Safety: after a live run, the real data dir and Slack were not touched
git status --short data/ ; ls data/ 2>/dev/null
```

Check by eye: one report JSON per suite under `evals/results/`, each naming the prompt hash and listing every
tool call per scenario; no test message in the Slack channel.

### Level 5: Additional Validation (Optional)

```bash
.venv/Scripts/python.exe evals/run_langsmith.py --reset-dataset   # needs LANGSMITH_API_KEY
```

---

## ACCEPTANCE CRITERIA

- [ ] AC 1 — No regression: the existing 14 tests pass, `scripts/verify_tools.py` lists all 12 profile tools,
      `reachy-mini-app-assistant check .` passes, and tool success results are unchanged.
- [ ] AC 2 — Every failure path of the six retail tools returns a dict containing `error`; none raises;
      none invents data; no `DeprecationWarning` from `datetime.utcnow()`.
- [ ] AC 3 — Each of these exists exactly once: the retail GET call, `contains_any`, classify → decide,
      classifier scenario loading, LangSmith key lookup. `generate_response`, `maybe_log_eval_to_langsmith`
      and `aggregate_summary` are gone; `BANNED_PHRASES` remains.
- [ ] AC 4 — Classifier evals have no label leakage, about 40 scenarios with a dev/holdout split, word-boundary
      matching, and a regenerated baseline whose old and new numbers are reported.
- [ ] AC 5 — The policy engine is still analytics only; no live-conversation behaviour changed.
- [ ] AC 6 — `ruff check .`, `ruff format --check .` and `mypy` pass with the configuration in `pyproject.toml`.
- [ ] AC 7 — A harness opens a text session with the same prompt and tool specs the robot uses, records tool
      calls and reply transcripts, runs with no robot code (or with `--robot`, per the spike), and reaches
      upstream internals only through `upstream_hooks.py`, with signature guards in `tests/test_upstream_hooks.py`.
- [ ] AC 8 — Tool-selection eval: about 30 single-turn cases scored on tools called and arguments.
- [ ] AC 9 — Agentic eval: about 12 multi-step cases scored on call order, restraint and arguments, using the
      real signal tools on seeded data in a temp directory.
- [ ] AC 10 — RAG eval: retrieval (hit@1, hit@3, MRR over about 30 golden queries against the backend) and
      groundedness (deterministic checks plus an optional Claude judge) over about 15 cases.
- [ ] AC 11 — Deterministic evals run in `pytest`. Each live eval is one command that writes a JSON report and
      exits 0 / 1 / 2 as specified, gated by `evals/thresholds.json` (PRD targets where the PRD sets them;
      tool-selection and retrieval report-only until the user confirms numbers).
- [ ] AC 12 — `README.md`, `plan.md`, `AGENTS.md` and `.env.example` describe the new layout and commands; no
      live eval writes to `data/` or posts to Slack.

---

## COMPLETION CHECKLIST

- [ ] All tasks completed in order
- [ ] Each task validation passed immediately
- [ ] All validation commands executed successfully
- [ ] Full test suite passes
- [ ] No linting or type checking errors
- [ ] Spike outcome recorded in `plan.md`
- [ ] First live baselines recorded in `plan.md`, with proposed thresholds awaiting the user
- [ ] Baseline regeneration announced with old and new numbers
- [ ] Acceptance criteria all met
- [ ] Nothing committed that should not be (`.env`, `data/`, `evals/results/`)

---

## OPEN QUESTIONS / ASSUMPTIONS

Settled by the user on 2026-12-08 (recorded in `plan.md`): hosted backend with our own harness; retail
backend as a black box with retrieval and groundedness measured; Claude judge plus deterministic checks;
fix classifiers, leave the policy engine as analytics; delete the unused code and add ruff and mypy;
deterministic evals in pytest and live evals gated on PRD thresholds; full coverage of RAG, agentic tool use
and tool selection.

Assumptions to confirm before or during execution:

- **Assumed — the hosted backend issues a session without the robot's hardware id.** Unverified; upstream
  simply omits the id when the daemon is unreachable, which suggests it is optional. Task 16 checks it first
  and has a decision tree. Branch 3 stops the work and comes back to the user.
- **Assumed — a Hugging Face token is available.** `plan.md` lists `hf auth login` as not yet done. Phases 1-3
  and all unit tests do not need it; Phase 4's spike and Phase 5 do.
- **Assumed — the judge model is `claude-opus-5-5`**, overridable with `KAREN_JUDGE_MODEL`. The interrupted
  question dialog suggested Sonnet 5.5; at this volume (about 15 short judgements per run) the cost difference
  is negligible. Set `KAREN_JUDGE_MODEL=claude-sonnet-5-5` to change it.
- **Assumed — Anthropic credentials may be absent.** Then the judge is skipped and reported as skipped; the
  deterministic groundedness checks still run.
- **Assumed — where both versions of a question differed, the fuller one applies**: RAG includes retrieval
  scoring (not only groundedness), and PRD thresholds gate from the start (not report-first), because the
  user's seventh answer asked for full evals. Tool-selection and retrieval thresholds are still set after the
  first run.
- **Assumed — removing `"hours": "We're open 24/7"` from the `get_store_info` failure result is wanted.** It is
  an invented fact served when the backend is down. If the store really is open 24/7, put it in `profile.md`.
- **Assumed — dataset sizes (about 40 / 30 / 12 / 30 / 15) are enough for a first baseline.** They are small;
  with `--repeat 3` a single scenario moves a pass rate by 1-3 points. Grow them from real interaction logs
  once the robot has run.

Question that would change the plan if answered differently:

- If the hosted backend's server-side model changes between runs, pass rates shift with no change on our
  side. The reports record date and backend description, but there is no way to pin the model. If repeatable
  numbers become necessary, a pinned stand-in model would have to be added as a second target.

## NOTES (open canvas)

### Deep Agents versus our own harness

| | Own harness on the `openai` SDK (chosen) | LangChain Deep Agents |
|---|---|---|
| What is evaluated | The robot's actual model, prompt, tool specs and session config | A text replica driven by a chat model we choose |
| Does a pass predict robot behaviour | Yes, apart from speech-to-text | No. A different model picks the tools |
| New dependencies | None (`openai` is already pinned by upstream) | `deepagents`, `langchain`, `langgraph`, a chat-model provider |
| Dependency risk | None | Version pressure against upstream's exact `openai==2.28.0` pin and its `httpx` stack |
| Code we own | About 200 lines: event loop, tool executors | Less loop code, but an adapter from our `Tool` classes to LangChain tools, plus a second prompt path |
| What it gives for free | Nothing | Planning, sub-agents, a virtual filesystem, LangSmith tracing |
| Do we need those | No. The system under test is a single realtime session with function calls | Not for evaluation |
| Repeatability | Model is server-side and unpinnable | Model can be pinned |
| Fit with `AGENTS.md` | Upstream reached through `upstream_hooks.py` only | Would add a parallel agent runtime beside the upstream one |

Deep Agents is a framework for **building** a long-running planning agent. This app's agent is already built
and runs inside the hosted realtime backend; what is missing is a way to **observe** it. Wrapping a different
model in Deep Agents would measure Deep Agents plus that model. Its one real advantage, a pinnable model, is
the "stand-in" option the user declined. If a pinned second target is ever wanted, the `ToolExecutor`
protocol and the scorers in this plan are model-agnostic and a second driver can be added beside
`RealtimeSession` without touching datasets or scoring.

### Why the session config comes from upstream's own builder

The value of these evals is that the model sees exactly what it sees on the robot. Rebuilding the session
config by hand would drift the first time upstream changes voice handling, audio formats or tool
conversion. Calling `_get_session_config` and `_build_realtime_client` unbound on a stand-in reuses upstream
without copying it, keeps all private-API contact in `upstream_hooks.py`, and the signature guards turn an
upstream rename into a failing test instead of a silent mismatch.

### What these evals do not see

- Speech-to-text errors, interruptions, background noise.
- The startup greeting and idle behaviour (the harness sends neither).
- Camera content (the `camera` tool is stubbed).
- Real latency including audio capture.

The turn tracer already records all of that for live conversations in `data/interaction_logs.jsonl`. Once the
robot has run, real turns from that log are the best source for new scenarios.

### Sequencing risk

Phases 1-3 are safe, offline and valuable on their own. Phase 4 starts with the one unknown (the spike). If
the spike fails, Phases 1-3 still stand, and the scorers, datasets, judge and retrieval eval (which never
touches the realtime backend) are still usable.

### Findings already visible, to carry into `plan.md`

- `get_store_info` invents opening hours when the backend is down.
- `record_interaction_signal` reports success even when the write failed.
- Two sample promos reference SKUs that no product has (`FOOD-HOTDOG-001`, `BEV-COFFEE-001`), so
  `get_active_promos(product_sku=...)` for the real hot dog or coffee SKU returns nothing.
- `start_backend.ps1` in the backend repo falls back to the **old** app's `.env` path.

## AMENDMENTS

- (none)
