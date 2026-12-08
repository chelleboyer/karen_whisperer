# Plan

## Where things stand (2026-12-08)

This repo replaces `C:\code\reachy_mini_karen_whisperer`. The code migration is done and verified off
the robot. **It has not yet run on the robot.**

Decisions taken:
- Latest upstream: `reachy-mini` 1.16, `reachy_mini_conversation_app` v1.3.1, hosted Hugging Face voice backend.
  OpenAI Realtime is no longer supported upstream, so the voice and model differ from the old app.
- Thin app, upstream as pinned dependencies, no vendored code.
- Dropped: PersonaPlex backend, the tutorial doc, extra personality variants, the Windows audio patch
  (upstream audio moved to GStreamer), the Gradio UI (upstream ships its own web UI).
- Tracing covers every tool call, built-in tools included, grouped per conversation turn.

Verified here:
- [x] 14 tests pass.
- [x] `reachy-mini-app-assistant check` passes, including install into a fresh environment.
- [x] Profile and all 12 tools load through the conversation app's own loader.
- [x] Local eval reproduces the old results exactly (intent 90, tone 40, policy 90, escalation 100 / 80).

## To finish the migration

Only you can do these:
- [ ] Update Reachy Mini Control so the daemon is on the 1.16 line (needs >= 1.11). The old repo will not
      run against the upgraded daemon.
- [ ] Create `.env` from `.env.example`; copy the Slack webhook and LangSmith key from the old repo's `.env`.
- [ ] `hf auth login` (or set `HF_TOKEN`) for the hosted voice backend.
- [ ] Install into the dashboard's app environment (see README) and start the tile.

On-robot checks:
- [ ] App appears as a tile, starts, stops and restarts cleanly three times.
- [ ] Audio works on Windows without the old WASAPI patch.
- [ ] A spoken product question triggers `lookup_product` against the backend on 8080.
- [ ] `escalate_to_slack` posts to Slack.
- [ ] `data/interaction_logs.jsonl` gains one line per turn, with tool calls attached.
- [ ] With `LANGSMITH_LIVE_LOGGING=1`, a `karen_whisperer_turn` trace appears with tool calls as children.

Then:
- [ ] First commit, create the GitHub repo, push.
- [ ] Publish the Hugging Face Space.
- [ ] Archive the old repo.

## Things to watch on the first run

- **Two tiles.** Installing this app also installs the stock conversation app, which registers its own
  dashboard entry. Start "karen_whisperer", not "reachy_mini_conversation_app".
- **Prompt tuning.** The prompt was written for `gpt-realtime`. It never mentions `lookup_product`,
  `get_active_promos` or `get_store_info`; the model only knows them from their tool descriptions.
  That was true in the old repo too, and is a prime candidate for the tool-selection evals.
- **Turn boundaries.** A turn ends at the next customer utterance or after 8 quiet seconds. A slow
  background tool that finishes after the customer speaks again is attributed to the later turn.
- **Voice.** The old profile used OpenAI's "cedar" voice. The profile now uses the backend default
  ("Aiden"). Add `voice = "..."` to `profile.md` to change it.

## Next: the three remaining fixes

Carried over unchanged from the old repo, so every issue below still exists here.

1. **The policy engine does not govern anything.** It classifies and logs each turn, but the model answers
   freely. The PRD says the policy engine controls behaviour and the model only phrases. Decide whether
   the decision should steer the live conversation or stay as analytics.
2. **The classifiers are brittle substring matchers.** `"sue"` matches "issue", `"law"` matches "lawn",
   any question counts as "confused", "angry" requires a `!` that speech-to-text rarely emits.
3. **Evals are thin and partly invalid.**
   - Label leakage: `evals/run_local.py` and `evals/run_langsmith.py` set `compliance_sensitive` from the
     expected answer.
   - 10 scenarios, one or two per intent.
   - Nothing evaluates what the robot actually says or which tools it calls.
   - No latency, banned-phrase or pass-rate metrics, although the PRD sets targets for them.
   - Open question: can the hosted backend be driven by text instead of audio? That decides how an
     offline tool-selection harness is built.

Already improved by the migration: the single-slot interaction state, the working-directory-relative
log path, blocking LangSmith calls on the realtime loop, and unlinked tool-call traces are all gone.

## Proposed: production readiness (evals + refactor), answered 2026-12-08

**Understanding.** Make the app production-ready by (a) removing duplicated and unused code and bringing
the older modules up to the standard of the newer ones, and (b) adding evaluations for tool calling,
agentic behaviour (multi-step signal → aggregate → escalate) and RAG (product lookup and grounded answers).
The detailed plan is `.claude/plans/production-readiness-evals-and-refactor.md`. Nothing is implemented yet.

**What the analysis found.**
- The hosted voice backend speaks the OpenAI Realtime protocol and accepts typed text
  (`conversation.item.create` with `input_text`). An eval harness can open its own session with our prompt
  and tool specs, send a customer line as text, and record which tools the model calls. No robot code runs.
  Unverified: the hosted ("deployed") mode asks the robot for a hardware id before it issues a session.
- The model behind the backend is chosen on the server; the client cannot see or pin it.
- Retrieval is not in this repo. `lookup_product` calls the retail backend, which does SQLite keyword
  search over about 44 sample products (Qdrant is optional there).
- Duplicates: the retail API call and its error handling (three tools), `_contains_any` (two classifiers),
  the classify → decide sequence (tracing and both eval runners), scenario loading, LangSmith key lookup
  (five places).
- Unused: `generate_response` (only `BANNED_PHRASES` is used), `aggregate_summary` in `run_langsmith.py`,
  `maybe_log_eval_to_langsmith` (superseded by `run_langsmith.py`), unreachable policy branches.
- Rule breaks: the two signal tools can raise; `escalate_to_slack` returns `success: False` without `error`.
- No linter or type checker is configured.

**Answers (2026-12-08): the recommendation on all six questions, plus a seventh.**
1. System under test: the real hosted backend, driven by text through a small harness of our own on the
   `openai` SDK, with tools stubbed. Deep Agents is compared in the plan but not used. First step is a
   spike to check whether a session is issued without the robot's hardware id.
2. RAG: the retail backend is a black box. Measure retrieval (golden queries with expected SKUs, hit rate
   and rank, against 8080) and groundedness (the answer states only what the tool returned). No changes
   to the backend's search.
3. Judge: Claude through the Anthropic API as an optional `evals` dependency, alongside deterministic
   checks (banned phrases, sentence count, price match) that need no key.
4. Classifiers and policy: fix the label leakage, switch to word-boundary matching, regenerate
   `evals/baseline_results.json`. The policy engine stays analytics only.
5. Deletions and tooling: delete `generate_response` (keep `BANNED_PHRASES`), `maybe_log_eval_to_langsmith`
   and `aggregate_summary`; add `ruff` and `mypy`.
6. Done means: deterministic evals run in `pytest`; live-backend evals are manual commands that write a
   report and exit non-zero below the PRD thresholds (intent >= 90%, escalation precision >= 90%, scenario
   pass rate >= 85%, median latency <= 2 s). The tool-selection threshold is set after the first run. No CI.
7. Scope: full evals, covering RAG, agentic multi-step tool use, and tool selection.
