# Thinker v4 (HIVE): specifications

These files are the complete plan to rebuild the multi-model assistant so that several cheaper models think together, check each other, and beat single models on cost and accuracy. They are written for two readers: **you** (the owner) and **a coding agent** that will build it.

## In one picture

```mermaid
flowchart LR
  Q[Question] --> T[Triage: what kind, how hard, checkable?]
  T -->|easy| S[One good cheap model]
  T -->|hard| H[Team of strong open models<br/>different companies, different strategies]
  T -->|big task| P[Planner + workers + judge]
  H --> V[Checks: run code, re-compute math,<br/>tests, cheap judges from other families]
  S --> V
  V --> R{Clear winner?}
  R -- yes --> A[Answer + confidence + cost]
  R -- no, and worth the money --> X[Show evidence to the two authors once<br/>or ask a stronger referee]
  X --> V
  P --> A
```

Every arrow that costs money follows one rule: **do the next step only if the expected gain in accuracy is worth more than its price** (04-math.md M8).

## Reading order

| # | File | What it gives you |
|---|---|---|
| 00 | [00-goals-and-reality-check.md](00-goals-and-reality-check.md) | Targets, honest limits, journal facts, decision gates |
| 01 | [01-diagnosis-current-system.md](01-diagnosis-current-system.md) | Why v3 teams did not beat Simple, where tokens are wasted |
| 02 | [02-architecture.md](02-architecture.md) | Services, components, request flow, tech stack, folders |
| 03 | [03-hive-engine.md](03-hive-engine.md) | **The core intelligence:** triage, tiers, team choice, checks, readout, stop rule, cross-examination, planner |
| 04 | [04-math.md](04-math.md) | Every formula with simple Input, Step, Output examples |
| 05 | [05-models-and-router.md](05-models-and-router.md) | Model registry, December 2026 pool, roles, learning which model is good at what |
| 06 | [06-token-economy-and-cache.md](06-token-economy-and-cache.md) | Prompt layout for caching, reasoning budgets, caches, cost ledger |
| 07 | [07-thought-bus.md](07-thought-bus.md) | How agents share findings live without extra calls |
| 08 | [08-tools-sandbox-mcp.md](08-tools-sandbox-mcp.md) | 30+ tools, sandbox, MCP connectors |
| 09 | [09-skills-system.md](09-skills-system.md) | 319 skills: format, retrieval, loading, evaluation |
| 10 | [10-files-rag-generation.md](10-files-rag-generation.md) | PDF Q&A in seconds, citations, creating PDF, Word, PowerPoint, Excel, HTML |
| 11 | [11-artifacts-panel.md](11-artifacts-panel.md) | The right-side panel like Claude |
| 12 | [12-memory.md](12-memory.md) | Memory across chats |
| 13 | [contracts/13-data-model.sql](contracts/13-data-model.sql) | Database schema with row-level security |
| 14 | [contracts/14-api.openapi.yaml](contracts/14-api.openapi.yaml) | Every endpoint and payload (OpenAPI 3.1, validated) |
| 15 | [contracts/15-events.schema.json](contracts/15-events.schema.json) | Every live event the UI receives (JSON Schema, validated) |
| 16 | [16-frontend-design-system.md](16-frontend-design-system.md) | Fonts, colors, spacing, every component and screen |
| 17 | [17-security.md](17-security.md) | Threats and defenses, privacy, safety |
| 18 | [18-observability-and-cost.md](18-observability-and-cost.md) | Traces, metrics, alerts, cost reconciliation |
| 19 | [19-evaluation-and-paper.md](19-evaluation-and-paper.md) | Benchmarks, baselines, ablations, statistics, paper outline, venues |
| 20 | [20-implementation-plan.md](20-implementation-plan.md) | **71 build steps** in 14 phases, each with input, output, files, functions, tests and done-when |
| 21 | [21-prior-art-and-harness-patterns.md](21-prior-art-and-harness-patterns.md) | Famous harnesses, papers and prompt collections studied, and what we took from each |
| 22 | [22-cascade-first.md](22-cascade-first.md) | **Read first if you already built v4.** Changes after the AIME 2026 run: cheap model first, evidence to accept, specialist or team only when needed. Overrides 03, 05, 06 and `config/hive.yaml` where they disagree |
| - | [prompts/](prompts/) | All role prompts (core system, triage, proposer, judges, planner, worker, and more) |
| - | [config/](config/) | Default engine settings, role-to-model map, model overlay |
| - | [../skills/](../skills/) | The 319-skill library, its source catalog and build tools |

## For the coding agent: start here

1. Read 02, then 20. Build phases in the order of 20 Appendix B.
2. Treat `contracts/` as law: generated OpenAPI must match `14-api.openapi.yaml`; events must validate against `15-events.schema.json`; migrations must match `13-data-model.sql`.
3. Copy `prompts/` to `backend/app/prompts/hive/` and `config/` to `config/`. Never put prompt text in code.
4. Run `python skills/_tools/build_skills.py --check` and `python skills/_tools/validate_skills.py` in CI.
5. Stop at each decision gate (00 section 6) and report results before continuing.

## Glossary (plain words)

| Word | Meaning |
|---|---|
| Tier (T0 to T5) | How much effort a question gets, from "answer from cache" to "full project with planner" |
| Arm | One way to answer: a model plus a strategy plus an effort level |
| Coverage | Share of questions that at least one team member solves |
| Readout | Choosing the final answer from several candidates using checks |
| Verifier | Anything that checks an answer: code run, math check, test, cheap judge |
| VOC (value of computation) | Expected gain in accuracy times V, minus cost; do a step only if positive |
| V | Dollars a correct answer is worth (set by mode and budget) |
| Thought Bus | Short shared notes between agents, delivered at tool calls |
| CAG | Put the whole document in the (cached) prompt instead of searching pieces |
| Cache-aligned layout | Prompt order that keeps the start identical across calls so providers charge the cheap cached price |
| HIVE-Open / HIVE-Max | Open-weight models only / plus an optional strong referee for a few hard questions |

## Status and limits of this package

- Written 2026-12-10. Model names, prices and leaderboard numbers are a public snapshot and must be re-read live (OpenRouter models API) before use.
- The OpenRouter key could not be used from the design machine (network blocked), so no live measurements are included. All performance claims are targets to be tested by the plan in 19.
- 22 was added after the first live results (AIME 2026, 30 problems, run with the built engine). Its numbers come from `eval-results/aime2026-final.jsonl` and can be reproduced with `scripts/replay_ladder.py`.
- Contracts were machine-checked: the SQL parses (136 statements), the OpenAPI document validates (47 paths, 43 schemas), the event schema validates and sample events pass, all config YAML parses, all 319 skills pass the Agent Skills format validator, and every worked example in 04-math.md was recomputed in code.
