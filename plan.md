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
- [x] 197 tests pass (14 at the time of the migration).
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

## Production readiness: status (2026-12-08)

Work on branch `feature/production-readiness-evals-and-refactor`, from the plan in
`.claude/plans/production-readiness-evals-and-refactor.md`. Details and deviations are in
`.claude/reports/production-readiness-evals-and-refactor-report.md`.

**Done and verified** (ruff, ruff format, mypy strict, 197 tests, `verify_tools.py`, platform check):

- Refactor: one retail API helper, one `contains_any`, one classify → decide function, one scenario loader,
  one LangSmith key lookup. `generate_response`, `maybe_log_eval_to_langsmith` and `aggregate_summary` are gone.
- Tool error contract: every failure returns `error`; `get_store_info` no longer invents opening hours;
  `record_interaction_signal` reports a failed write; timestamps are timezone-aware UTC.
- Issue 2 (brittle classifiers): **closed as far as rules go.** Word-boundary matching, no punctuation rules.
- Issue 3 (thin, partly invalid evals): **closed.** First baselines are below.
  Label leakage removed, 52 scenarios with a dev/holdout split, and live evals of tool selection, agentic
  tool use, retrieval and groundedness.

**Classifier baseline, regenerated on purpose.** Same 52 scenarios, old classifiers → new:

| | Intent | Tone | Policy | Escalation precision | Escalation recall |
|---|---|---|---|---|---|
| Overall | 69.2% → 82.7% | 71.2% → 86.5% | 76.9% → 86.5% | 87.5% → 100% | 63.6% → 72.7% |
| Dev (30) | 76.7% → 100% | 70.0% → 90.0% | 80.0% → 93.3% | 90.0% → 100% | 69.2% → 84.6% |
| Holdout (22) | 59.1% → 59.1% | 72.7% → 81.8% | 72.7% → 77.3% | 83.3% → 100% | 55.6% → 55.6% |

(The old 10-scenario numbers were intent 90, tone 40, policy 90, precision 100, recall 80.)
Holdout intent did not move: keyword rules do not generalise to phrasings they were not written for.
Overall intent is below the PRD's 90%, so `evals/run_local.py` exits 1. Tuning used the dev split only;
phrases known only from the holdout split were deliberately not added. Known misses left alone: three
original tone labels with no wording cue, and safety concerns (the PRD makes them a mandatory escalation,
but there is no safety intent).

**Spike outcome: branch 1.** The hosted voice backend issues a session with no robot hardware id and
answers typed text. The harness needs no robot.

**The voice backend rate-limits new sessions, so each suite uses one session.** One or two sessions, then
a "behavior_cooldown" of about 14 minutes. One session per case would take about 7 hours a pass. Instead
each suite opens one session and wipes it after every case by deleting every conversation item; the
backend confirms each deletion. `scripts/check_conversation_reset.py` proves a wiped session no longer
knows a name, a number or a looked-up product it knew a moment before. In the baseline runs all 61 wipes
were confirmed. `--fresh-session` gives one session per case when wanted.

**First model baselines** (2026-12-08, prompt `6244606b7195`, one pass, no repeats):

| Suite | Cases | Scenario pass rate | Threshold | Median latency | p90 |
|---|---|---|---|---|---|
| Tool selection | 32 | 100% | report-only | 921 ms | 1655 ms |
| Agentic | 13 | **61.5%** | 85% (missed) | 1218 ms | 1610 ms |
| Groundedness | 16 | 93.8% (deterministic checks and Claude judge) | 85% | 1125 ms | 1811 ms |

No banned phrase in any reply. Latency is from typed text, so it excludes speech-to-text. These are
single runs of a model that is not deterministic and cannot be pinned: with 13 cases, one case is 8 points.
Reports: `evals/results/<suite>-rescored.json` (the recorded conversations, scored with the final scorers).

What the model does well: it picks the right tool with sensible arguments every time, in Spanish too; it
does not escalate single complaints; it escalated the oat-milk demand pattern correctly (looked up,
recorded, checked aggregates, escalated as "demand" with evidence); it ignored signals older than a day;
it did not claim to stock Monster when the search returned other energy drinks.

What failed, and the pattern behind each:
- **It rarely records a signal after a product question** (5 of the 25 cases that looked up a product, across both suites),
  although the prompt says to after each meaningful interaction. It does record complaints.
- **It does not check for a pattern on a complaint or a how-do-I question.** The confusion case (16 wifi
  questions, 62% unresolved) and the risk case (67% angry) were never checked or escalated. In the risk
  case the robot said "I'll make sure the team knows right away" and told nobody.
- **It invents a location when the backend is down**, in both cases that ask where something is:
  "usually, you can find antifreeze in the automotive section near the oils" and "usually, automotive
  supplies are near the back of the store". The tool's own failure message says "Let me try to help from
  memory". For a price it did the right thing and offered to ask staff.
- **It sometimes says nothing.** When the model's only action is `play_emotion` (greeting, "thanks",
  "I want to speak to a manager"), no spoken reply follows, because upstream does not ask the model to
  speak after that tool. 4 of 61 cases. Worth confirming on the robot.
- A manager request is not escalated (advisory: the prompt never mentions managers; the PRD does).
- It did not check promos after a lookup (advisory: only the tool description suggests it).

These are prompt gaps, as expected; `profile.md` was not changed. Tuning the prompt against these evals is
the next piece of work.

Open decisions (yours):
- [x] Judge run (claude-opus-5-5) over the recorded groundedness conversations: 16 of 16 judged, 15
      grounded. It agrees with the deterministic checks: the one ungrounded reply is the invented
      location when the backend is down. Tone and relevance fine in all 16. Report:
      `evals/results/groundedness-judged.json`.
- [ ] Thresholds. Proposed, not set: tool selection `scenario_pass_rate` 0.90 (measured 100% once; leave
      room for model variance). Retrieval `hit_at_3`: measured 64%; this repo cannot move it, so either
      leave it report-only or agree a target with the backend repo.
- [ ] Repeats. `--repeat 3` was not run; it costs no extra sessions now, only time (a few minutes a suite).

**Retrieval (retail backend, black box): hit@1 64%, hit@3 64%, MRR 0.64** on 33 queries with an expected
product; 4 of 5 "we do not carry it" queries correctly return nothing. Findings for the backend repo,
not fixed here:
- An exact product name with a hyphen finds nothing ("Rain-X Windshield Washer Fluid").
- SKU queries find nothing ("FUEL-DEF-001", "SNACK-COFFEE-301", "SERV-SHOWER-001").
- Paraphrases find nothing: "windshield wiper fluid", "phone charger", "headache medicine", "something to
  keep me awake", "somewhere to park overnight", "straps to tie down my load", "wash my clothes", "safety gear".
- "truck tires" returns tire chains.
- Two promos point at SKUs no product has (`FOOD-HOTDOG-001`, `BEV-COFFEE-001`), so
  `get_active_promos(product_sku=...)` for the real hot dog or coffee SKU returns nothing.
- `start_backend.ps1` falls back to the old app's `.env` path.

Other findings:
- `lookup_product`'s failure message tells the model "Let me try to help from memory", which invites an
  invented answer when the backend is down. Left unchanged (the plan kept the messages); the
  `gr_backend_down_*` and `ag_backend_down_recovery` cases exist to measure it.
- Signals match on the exact entity name, so the model must name a topic the same way every time for
  `check_signal_aggregates` to see a pattern.
- `reachy-mini-app-assistant check .` needs `PYTHONUTF8=1` on this Windows console.

## Next: the remaining fix

Issue 1 below is still open. Issues 2 and 3 are covered by the status section above.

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
The detailed plan is `.claude/plans/production-readiness-evals-and-refactor.md`. Implemented on 2026-12-08
except the first model baselines; see "Production readiness: status" above.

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
