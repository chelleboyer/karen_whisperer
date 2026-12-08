# Karen Whisperer: guide for AI agents

A Reachy Mini **Python app**: a retail voice assistant built as a thin layer on the Reachy Mini
conversation app. Read `README.md` for the layout and how to run it, and `plan.md` for what is done and
what is next. If `agents.local.md` exists, read it first: it holds this machine's robot type and paths.

## Rules that keep the app working

- **Never copy or edit upstream code.** `reachy-mini` and `reachy_mini_conversation_app` are pinned
  dependencies in `pyproject.toml`. If you need behaviour upstream does not expose, add it to
  `karen_whisperer/upstream_hooks.py`, the only module allowed to touch upstream internals, and cover
  it in `tests/test_upstream_hooks.py`.
- **`karen_whisperer/environment.py` must not import the conversation app.** Upstream reads its
  configuration from the environment at import time, so `configure()` has to run first. This is why
  `main.py` has imports after a function call.
- **One file per tool, named after the tool.** `tools/<tool_name>.py` holds a `Tool` subclass whose
  `name` equals the file name, and the name must be listed in `default_tools` in
  `profiles/retail_assistant/profile.md`. Tool files are loaded by path, so they import shared code
  from the `karen_whisperer` package with absolute imports, never relative ones.
- **Tools return `{"error": ...}` instead of raising**, so a failure never breaks the conversation.
- **Nothing on the realtime loop may block.** Tracing work happens on the worker thread in `tracing.py`.
- **Keep the platform structure**: the `reachy_mini_apps` entry point, `class KarenWhisperer(ReachyMiniApp)`
  in `karen_whisperer/main.py`, the README front matter tags, and root `index.html` / `style.css`.
  Check with `reachy-mini-app-assistant check .` (set `PYTHONUTF8=1` first on Windows).
- **Never commit `.env` or anything under `data/`.**

## Before handing work back

```powershell
.venv\Scripts\python.exe -m ruff check .
.venv\Scripts\python.exe -m ruff format --check .
.venv\Scripts\python.exe -m mypy
.venv\Scripts\python.exe -m pytest -q
.venv\Scripts\python.exe scripts\verify_tools.py
```

`tests/test_migration_baseline.py` pins the policy stack to its pre-migration behaviour. When you change
the classifiers on purpose, regenerate `evals/baseline_results.json` with `evals/run_local.py --write-baseline`
and say so, with the old and new numbers.

Live evals (`evals/run_*.py`, see the README) must only run tools inside
`harness.isolated_tool_environment()`: a throwaway data directory with `SLACK_WEBHOOK_URL` unset.

## Working with the user

Explain as you go and do not assume prior robotics knowledge. Before a non-trivial change, write your
understanding, approach and open questions into `plan.md` and wait for answers.

## Reference

SDK guides and skills ship with the SDK source: https://github.com/pollen-robotics/reachy_mini
(`AGENTS.md`, `skills/`, `docs/source/`). Conversation app internals and its contribution rules:
https://github.com/pollen-robotics/reachy_mini_conversation_app.
