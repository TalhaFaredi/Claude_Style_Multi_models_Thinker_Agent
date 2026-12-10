# 01. Diagnosis of the current system (v3)

What we found in the repository on 2026-12-10, why "teams did not beat Simple", and where tokens are wasted. Every item has a fix that later specs implement.

## 1. Why the Thinker team does not beat Simple

| # | Finding (file) | Why it hurts | Fix in v4 |
|---|---|---|---|
| D1 | The test set was six easy questions (for example "25% discount then 10% tax"). Simple already scored 100%. (`spec-audit/live-acceptance-2026-11-10.json`) | When the single model is already right, a team can only add cost. This says nothing about hard questions. | Evaluate on hard, verifiable, contamination-free benchmarks (19-evaluation-and-paper.md). |
| D2 | Team agents are capped at 700 output tokens and told "under 350 words"; reasoning was switched off for agents after a model spent its budget on thinking (`modes/thinker/rounds.py`, `AGENT_MAX_TOKENS = 700`). | Thinking depth is the main lever for hard questions. Capping it removes the benefit of a team. | Per-question thinking budget from the math model (04 section M10) with a guaranteed answer reserve so thinking never eats the answer (06 section 4). |
| D3 | Same-model teams are copies with role prompts and temperatures 0.3 to 1.0 (Solver, Critic, Fact-checker, Simplifier, Devil's advocate). | Copies of one model make the same mistakes (correlated errors). "Simplifier" and "Devil's advocate" answers are often *worse* on purpose, and they get a vote. | Diversity by *strategy* (direct, plan-then-solve, write-code, work-backwards) and by *vendor*, only among strong models (03 section 4.3). |
| D4 | Debate rounds show other agents' answers and ask to revise; a cheap judge decides agreement. | Research (NeurIPS 2025) shows debate without new evidence is a martingale: on average it does not move toward the truth; agents mostly copy the majority. | Debate only when there is "headroom" and only with *evidence* (failed tests, checker notes), max 1 to 2 rounds (03 section 4.8). |
| D5 | A composer LLM merges answers. (`modes/thinker/composer.py`) | Merging averages right and wrong parts. It also cannot tell which agent is right without checks. | Verification-aware readout: run checks, combine weak verifiers with learned weights, then pick (03 section 4.6). |
| D6 | The Checker is a small model (Llama 3.1 8B, later Qwen 3.7 Flash) that failed correct answers (3 of 4 on one file case). | False "fail" triggers retries: pure waste. False "pass" lets errors through. | Checkers are measured (true and false positive rates per domain) and combined; executable checks first (03 section 4.5, 04 section M6). |
| D7 | No difficulty-based compute. Thinker always runs the whole team. | Easy questions pay team price. Hard questions get the same small budget. | Triage plus compute ladder T0 to T5 (03 sections 4.1 and 4.2). |
| D8 | No early stopping except an LLM judge call after each round. | Even when three agents agree, the system pays for more steps and the judge. | Statistical stopping rule with no extra model call (04 section M7). |

## 2. Where tokens and money are wasted

| # | Finding (file) | Waste | Fix |
|---|---|---|---|
| W1 | Each agent's role text is appended to the *first* system message (`rounds.py`, `_messages_for`: `msgs[0] = system + role`). | The cached prefix (rules, documents, memory, history) differs per agent, so agents of the same model cannot share the provider's prompt cache. | Role card goes at the end (layer L5), shared prefix stays byte-identical (06 section 2). |
| W2 | Every debate round re-sends the full context to every agent. | Cost grows as agents x rounds x context. | Cached prefix plus short evidence notes only; usually no debate at all. |
| W3 | Router, checker, judge and ledger calls on many turns (`pipeline/router.py`, `pipeline/checker.py`, `memory/ledger`). | Small calls add latency and fixed cost to every message. | Rules and embeddings first; a small model only when uncertain. Checker only where verification has value (VOC rule). |
| W4 | Thinking requested at "low" on models that then return empty text; the client retries without thinking. | The wasted call is paid once per model per process. | `max_tokens = reasoning_budget + answer_reserve`; detect `finish_reason = length` with empty content before it happens (06 section 4). |
| W5 | Skills chosen by keyword triggers; best 1 or 2 bodies injected. (`skills/__init__.py`) | Wrong skill on common words; full bodies cost tokens even when unused. | Hybrid retrieval shortlist plus `load_skill` on demand (progressive disclosure, 09). |
| W6 | Web gather and file context rebuilt before composer-only retries (audit item O11). | Extra tool calls and rewrite calls. | Content-addressed tool and context caches in Redis (06 section 6). |
| W7 | Run state lives in server memory; single process only (`SPEC-ADDENDUM-v3.md` A18). | Restarts lose work; cannot scale workers. | Durable run checkpoints in Postgres, events in Redis Streams (02, 07). |

## 3. What to keep from v3

The v3 code has good parts that we keep and port:

- Budget reservations before each call and honest "estimated vs. reported" cost labels (`core/costmeter.py`).
- Plan approval with versioning, step checkpoints, Stop that keeps partial work (`modes/planner`).
- Prompt files outside Python with `$placeholders` and a prompt viewer (`app/prompts`).
- Checked compaction that keeps numbers, names and dates (`memory/compaction.py`).
- File fingerprints and reader caches; local OCR; page citations (`files/`).
- Design tokens and fonts (Inter, Source Serif 4) (`frontend/src/styles/tokens.css`).
- The 26 existing skills (they are migrated into the new library format).

## 4. What changes in architecture

| v3 | v4 |
|---|---|
| Three fixed modes chosen by the user | One engine with a compute ladder; user modes become caps and preferences |
| SQLite, in-memory runs | Postgres (Supabase) with row-level security, Redis for streams, queues and caches |
| Thinker = debate plus composer | HIVE = triage, coverage-selected proposals, checks, weighted readout, adaptive stop |
| Planner = fixed plan, steps run alone or with team | Cursor-style planner, workers with fresh context, judge per cycle, rolling plan, Thought Bus |
| Tools: 5 built-in, no sandbox by default | 30+ built-in tools, sandbox adapters, MCP client (spec 2026-07-28) |
| 26 skills by keywords | 319 skills, Agent Skills format, retrieval plus on-demand loading |
| Outputs: text, md, pdf, png, html, code | Plus docx, pptx, xlsx, charts, diagrams, React and HTML apps in a right-side artifact panel with versions |
