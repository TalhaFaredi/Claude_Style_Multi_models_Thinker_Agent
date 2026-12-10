# Build status against the HIVE specification

Updated 2026-12-10. This file says what exists in the code today, what is partial, and what is not built yet, phase by phase (20-implementation-plan.md). It also lists every place where the code deviates from the spec, and why.

Scope of the first build session: the HIVE engine and the evaluation harness (the parts that decide answer quality and cost), built **local-first**: SQLite instead of Postgres/Supabase, in-process queues and streams instead of Redis, and a local restricted executor instead of a gVisor/microVM sandbox. Docker, Postgres and Redis are not installed on the build machine. The interfaces follow the spec so the infrastructure adapters can be added without changing the engine.

## How to use it

- In the app, the **Thinker** button runs HIVE (`THINKER_ENGINE=hive`, the default). `THINKER_ENGINE=legacy` restores the v3 debate.
- `HIVE_POOL=open` (default) uses open-weight models only, for proposers, checkers, judges and the referee (HIVE-Open). `max` also allows a frontier referee (HIVE-Max).
- Tunables are in `config/hive.yaml`, `config/roles.yaml` and `config/models.overlay.yaml`. Prompts are in `backend/app/prompts/hive/`, copied from `specs/prompts/`.
- Benchmarks: `backend/scripts/run_eval.py` (see its docstring). Results and reports go to `eval-results/`.

## Status by phase

Legend: **done** = built and tested offline; **partial** = the core is built, the listed parts are missing; **not built** = later phase.

| Phase | Status | What exists | Missing |
|---|---|---|---|
| P0 Foundations | partial | Typed YAML config (`core/hiveconfig.py`), pinned requirements | uv/pyproject, ruff/mypy CI, Makefile, docker-compose, pre-commit |
| P1 Data, auth, storage | not built | SQLite tables for learning (`arm_stats`, `engine_decisions`, `verifier_calibration`) | Postgres + pgvector, RLS, Supabase Auth and Storage, v3 migration |
| P2 LLM layer | partial | Existing client plus exact reasoning budgets (`reasoning.max_tokens` and an answer reserve), sticky `session_id`, empty-answer retry with the budget halved; `llm/pricing.py` (M1, M2); `llm/reasoning.py` (M10); live catalog with an overlay for families and open weights | HTTP/2 client rewrite, provider quantization filters, `:exacto`, price history, catalog sync job, embeddings |
| P3 Context, ledger, events, runs | partial | Cache-aligned layout L0 to L6 (`context/layout.py`, golden tests); budget reservations (existing in-process meter); v4 events emitted by the engine and mapped to the current UI | Redis ledger with Lua, generation-cost reconciliation, Redis Streams SSE with resume, durable run checkpoints |
| P4 Tools, sandbox, MCP | partial | HIVE agent tools `code_exec`, `share_insight`, `checkpoint` through one executor with an allow-list; local restricted Python executor (`sandbox/local.py`); the v3 tools remain for Simple mode | 27 of the 30 spec tools, E2B, Daytona and gVisor adapters, MCP client |
| P5 Skills | not built | The 26 v3 skills still work in Simple and legacy modes | The 319-skill library, retrieval, `load_skill` |
| P6 HIVE engine | **mostly done** | Triage (rules, plus a small model when unsure), tier policy, coverage-greedy team with the Self-MoA guard, Thompson single-model choice, strategies, proposer tool loop with `FINAL:` contract repair, canonicalization (numbers, units, sympy expressions, choices, text, code), verifiers (format, exec_math, judge_pairwise, judge_rubric, cross-exam decisive checks, referee), weighted readout with independence groups and a "none" option, M7 stop rule, VOC loop with learned-gain hook, cross-examination, escalation, T2 to T3 escalation, stop broadcast | Embedding k-NN triage, exec_code (needs a real sandbox), citation and grounding verifiers, logprob confidence, durable steps (P6.9), replay store and simulator (P6.11), answer caches (P6.12) |
| P7 Planner and Thought Bus | partial | Thought Bus (in-process): evidence-only policy, injection filter, ranking, piggyback delivery, stop broadcast | Planner, workers, cycle judge, handoff (the v3 planner still runs) |
| P8 Files | not built | v3 file reading is reused through the memory context (layer L3) | Signed uploads, fast ingest, CAG/RAG switch, chunk index |
| P9 Artifacts | not built | v3 output builder (PDF, PNG and others) | Artifact service, builders, render checks, usercontent origin |
| P10 Frontend | not built | HIVE appears in the current UI: triage and team notes, one lane per agent, the readout as the "composer" card, the answer | The spec 16 design system, artifact panel, readout bars, team board (Node is not installed on the build machine) |
| P11 Learning loop | partial | Arm statistics updated from exec-check labels (weight 0.8) and benchmark dev-split labels (1.0); verifier calibration counts; learned VOC gains once a bucket has 30 rows | k-means clusters, correlation matrix job, isotonic calibration, reasoning-curve fits |
| P12 Evaluation | partial | Frozen suites AIME 2026 (30) and HMMT Feb 2026 (33) with hash manifest and dev/test split; exact scorer; single-model and HIVE systems; resumable runner with a hard cap; report with bootstrap CIs, McNemar and Pareto front | Other benchmark families, self-consistency, MoA, debate and router baselines |
| P13 Security and launch | not built | | |

Tests: `backend` 250 offline tests pass (98 of them for HIVE, including every worked example of 04-math.md: M1 to M10 and M13).

## Deviations from the spec (and why)

1. **Vote scale in the readout (03 section 4.6).** Each answer group scores `sum(logit(p_model))` plus `(n - 1) * ln(1/q)` for agreement, where q is the chance two wrong answers coincide (`readout.collision`). This is the likelihood ratio under independent errors, so a lone answer gets P equal to its model's accuracy, and agreement between different vendors counts more than agreement between copies (04 M4). On this scale "none is right" sits at 0, not -2.0.
2. **Calibration defaults.** `exec_math` starts at a = 0.80, b = 0.08, because an independent program written by a cheap model is weaker evidence than real unit tests (0.95/0.05). The format check starts at 0.98/0.90. All are replaced by measured rates after 50 labels.
3. **Clusters** are `domain:answer_type` until the embedding k-means job exists (P11.1).
4. **T5 maps to T4** until the planner (P7) exists.
5. **Local restricted executor instead of a sandbox VM.** It refuses imports outside a math allow-list and denies file, network, process and introspection features. It is enough for math checks and program-of-thought, and it is why `exec_code` (arbitrary code) abstains without Docker. It is not a production isolation boundary.
6. **HIVE-Open is open-weight end to end.** Judges, the math-program writer, triage and the referee also come from open-weight models when `HIVE_POOL=open`, so the "open models only" claim holds for the whole system, not only the proposers.
7. **Contract repair.** If a proposer forgets the `FINAL:` line, one short follow-up asks for it, instead of discarding a paid answer.
8. **Program output is never auto-shared on the Thought Bus** during proposals: it is usually the answer itself, and sharing it would make the votes copies of each other (03 section 5).
9. **Model pool.** `amazon/ergo` and `qwen/qwen-4-35b-a3b` are not in the OpenRouter catalog (checked 2026-12-10); the pool skips them automatically.

## First live comparison (2026-12-10): AIME 2026, all 30 problems

Same `FINAL:` instructions for every system; single models get an 8,000-token reasoning cap. Full table and paired statistics: `eval-results/aime2026-final.md`; raw rows: `eval-results/*.jsonl`.

| System | Correct | $ per problem | $ per solved |
|---|---|---|---|
| GPT-6.1 Sol (single) | 30/30 | 0.0127 | 0.0127 |
| Claude Sonnet 5.5 (single) | 29/30 | 0.0210 | 0.0217 |
| **HIVE-Open v3** (open-weight models only) | **27/30** | 0.0195 | 0.0217 |
| DeepSeek V4.1 Flash (single, best cheap open model) | 24/30 | 0.0023 | 0.0028 |

What this shows, honestly:

1. **HIVE-Open does not beat Claude Sonnet 5.5 or GPT-6.1 Sol here.** It is 2 and 3 problems behind. With 30 problems none of the differences is statistically significant (McNemar), but the point estimates favor the frontier models, and GPT-6.1 Sol is both more accurate and cheaper. Targets T1 and T4 of 00-goals are **not met yet**.
2. HIVE-Open is 3 problems ahead of its best single open model, at about 8 times the cost. That is not significant either.
3. The frontier models used few reasoning tokens (1,200 and 2,000 per problem), so the 8,000-token cap did not hold them back.
4. **These 30 problems are now development data, not a clean test.** Two HIVE defects were found on them and fixed between runs: v1 got 24/30 and returned nothing when a tier's latency target passed; v2 stopped after one unreadable answer. Runs v1 and v2 are kept in `eval-results/`. A fair claim needs a held-out set (for example HMMT February 2026, `--suite hmmt2026`) run once with the frozen engine.
5. Spend for all live runs in this session: about $2.80 of the $5 key limit.

Most useful next steps for accuracy: per-cluster calibration from dev labels (P11), a stronger first proposal on hard items (triage put 22 of 30 AIME problems in T2, single model), and the self-consistency and router baselines (P12.2).

## v4.1 cascade-first (specs/22), built 2026-12-10, engine tag `v4.1-frozen`

Built: `engine/ladder.py` (R1 to R5), the evidence accept rule (`readout.evidence`: exec pass, cross-family agreement, trusted model; a failed exec check vetoes), no same-model retry after an empty answer, in-flight costs counted against the cap, `solver_order` and specialists in `config/roles.yaml`, the `ladder` block in `config/hive.yaml`, R1 reasoning budget 9,000 tokens, eval systems `ladder-open`, `ladder-max`, `cascade:`, `sc3:`, learning frozen during eval runs. The 319-skill library (`skills/`) is wired in: BM25 shortlist in layer L5, `load_skill`, `search_skills`, `skill_resource`, preload only on a trigger-phrase match. `GET /v1/prompts` added. 261 offline tests pass, including the 6 tests of specs/22 section 5.

### Held-out run: HMMT February 2026 (frozen engine, learning frozen, no fixes after results)

Stopped at the OpenRouter credit limit after 16 of 33 problems finished for all five systems (2 refused calls excluded, not counted as wrong). Full table: `eval-results/hmmt2026-clean.md`.

| System | Correct (16) | $ per problem |
|---|---|---|
| Claude Sonnet 5.5 | 14 | 0.0198 |
| Ladder-Max | 11 | 0.0166 |
| Ladder-Open | 11 | 0.0166 |
| DeepSeek V4.1 Flash alone | 10 | 0.0029 |
| GPT-6.1 Sol | 8 | 0.0104 |

Answers the ladders marked verified: 11 of 12 correct (91.7%). Unverified: 0 of 4 correct, so the label carries real information. Gates (specs/22 section 6): L1 accuracy part passes (11 vs GPT 8) but cost fails (160% of GPT, target 60%); L2 fails (11 vs DeepSeek 10, target +3; 5.7 times its cost, target 3); L3 fails (91.7%, target 98%). No difference here is statistically significant (16 problems).
