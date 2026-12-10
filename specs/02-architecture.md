# 02. System architecture

This file shows the big blocks, how a request flows, the tech stack, and the code layout. Names defined here are used in every other spec.

## 1. Big picture

```mermaid
flowchart LR
  U[User browser] -->|HTTPS REST + SSE| API[API service FastAPI]
  API --> AUTH[Supabase Auth]
  API --> PG[(Postgres + pgvector Supabase)]
  API --> R[(Redis 8: streams, queues, caches)]
  API --> ST[(Object storage Supabase Storage)]
  API --> ENG[Engine workers HIVE]
  ENG --> LLM[LLM gateway client]
  LLM --> OR[OpenRouter API]
  ENG --> TOOLS[Tool runtime]
  TOOLS --> SB[Sandbox: E2B or Daytona or Docker+gVisor]
  TOOLS --> MCP[MCP servers remote and local]
  TOOLS --> WEB[Web search and fetch providers]
  ENG --> R
  ENG --> PG
  ING[Ingest workers] --> ST
  ING --> PG
  ING --> R
```

Simple words: the browser talks to one API. The API saves data in Postgres, keeps fast-moving things in Redis, and hands the thinking work to engine workers. Engine workers call models through OpenRouter, run tools in a safe sandbox, and stream every event back to the browser.

## 2. Services (deployable units)

| Service | Process | Scales by | Responsibility |
|---|---|---|---|
| `api` | FastAPI (uvicorn), stateless | CPU, connections | Auth, validation, CRUD, SSE fan-out from Redis, rate limits, file upload URLs |
| `engine` | Python asyncio workers (arq) consuming `q:runs` | Runs in flight | HIVE controller, planner, workers, verifiers, Thought Bus |
| `ingest` | Python workers consuming `q:ingest` | Files in flight | Parse, OCR, chunk, embed, index, document cards |
| `scheduler` | One small process (arq cron) | - | Model catalog sync (6 h), cost reconciliation (5 min), calibration jobs (nightly), cleanups |
| `web` | Next.js 16 (Node 22) | Requests | UI, server components for static pages, client app |
| `postgres` | Supabase Postgres 17 with pgvector and pg_trgm | Vertical, read replicas | System of record |
| `redis` | Redis 8 (or Valkey 8) | Memory | Streams, queues, caches, rate limits, locks |
| `sandbox` | Managed (E2B or Daytona) or self-hosted Docker with gVisor | Sessions | Code execution, file conversion, browser automation |

Local development runs all of them with `docker compose` (see 20-implementation-plan.md step P0.3).

## 3. Engine internals

```mermaid
flowchart TB
  IN[Intake: safety screen, attachments, context build] --> TRI[Triage: domain, difficulty, verifiability, output kind]
  TRI --> CACHE{Exact or semantic cache hit?}
  CACHE -- yes --> FIN
  CACHE -- no --> POL[Tier policy: T1..T5 from mode, difficulty, budget]
  POL -->|T1/T2| SINGLE[Single best-value model + checks]
  POL -->|T3/T4| HIVE[HIVE VOC loop: propose, verify, stop or continue, cross-examine]
  POL -->|T5| PLAN[Planner: task graph, workers, judge cycles]
  PLAN -->|hard subquestion| HIVE
  SINGLE --> READ[Readout: weighted verifier fusion]
  HIVE --> READ
  PLAN --> ASM[Assemble deliverables and artifacts]
  READ --> FIN[Finalize: format, citations, artifacts, cost]
  ASM --> FIN
  FIN --> LEARN[Learn: update model stats, calibration, caches]
  subgraph Shared
    REG[Model registry and router]
    CTX[Context builder cache-aligned]
    SK[Skills library]
    TL[Tools and MCP]
    TB[Thought Bus Redis Streams]
    LED[Cost ledger and budgets]
  end
```

Component list (module paths are under `backend/app/`):

| Component | Module | Input | Output |
|---|---|---|---|
| Intake | `engine/intake.py` | user message, attachments, chat id | `RunInput` (normalized text, files, flags) |
| Triage | `engine/triage.py` | `RunInput` | `TriageResult` {domain, task_type, difficulty 0..1, verifiability, answer_type, needs_tools, output_kind, cluster_id, confidence} |
| Tier policy | `engine/tiers.py` | triage, mode, budget | `TierDecision` {tier, value_usd, caps} |
| Router | `router/pool.py`, `router/coverage.py`, `router/bandit.py` | cluster, role, budget | ordered model list with efforts |
| Context builder | `context/builder.py` | run, role, model | message list in cache-aligned layers L0..L6 |
| HIVE controller | `engine/controller.py` | run state | final candidate with probability and evidence |
| Proposer | `engine/proposer.py` | model, strategy, context | `Candidate` |
| Verifiers | `engine/verifiers/*` | candidate(s) | `VerifierResult` {verifier, pass, score, notes, cost} |
| Readout | `engine/readout.py` | candidates, verifier results, stats | chosen answer, P(correct), explanation |
| Planner | `engine/planner/*` | goal, context | `TaskGraph`, task results, deliverables |
| Thought Bus | `bus/thoughtbus.py` | insights | ranked notes injected into agents |
| Ledger | `ledger/*` | every call | reservations, actual cost, budgets |
| Learn | `router/stats.py`, `engine/verifiers/calibration.py` | finished runs | updated posteriors and verifier rates |

## 4. One request, step by step

```mermaid
sequenceDiagram
  participant B as Browser
  participant A as API
  participant Q as Redis queue
  participant E as Engine worker
  participant O as OpenRouter
  participant S as Sandbox
  B->>A: POST /v1/chats/{id}/messages {text, mode, files}
  A->>A: auth, rate limit, budget check, create run row
  A->>Q: enqueue run_id
  A-->>B: 202 {run_id, events_url}
  B->>A: GET /v1/runs/{run_id}/events (SSE)
  A->>A: XREAD ev:{run_id} and forward
  E->>Q: take run_id
  E->>E: intake, triage, tier
  E-->>A: event run.tier_selected (via Redis stream)
  par proposals
    E->>O: model A (stream)
    E->>O: model B (stream)
  end
  E->>S: run checks (tests, math)
  E->>E: readout, stop rule
  E->>O: final answer formatting (only if needed)
  E-->>A: answer.delta ... answer.completed, cost.update
  E->>E: learn, persist, cache
  A-->>B: SSE events until run.completed
```

Rules:

1. The API never calls models. It only enqueues and streams. This keeps API latency stable.
2. Every event is written once to `ev:{run_id}` (Redis Stream). The API forwards it. On reconnect the browser sends `Last-Event-ID` and the API replays from that id.
3. Every engine step writes a checkpoint row (`run_steps`). If a worker dies, another worker resumes from the last checkpoint (idempotent steps, see 20 step P6.9).

## 5. Tech stack (pin exact versions at implementation time)

| Layer | Choice | Why |
|---|---|---|
| Backend language | Python 3.12 | Existing code, best AI library support |
| API | FastAPI + uvicorn + pydantic v2 | Existing; async; OpenAPI generation |
| Jobs | arq (asyncio, Redis) | Light, async-native |
| DB access | SQLAlchemy 2 async + asyncpg; Alembic migrations | Typed models, migrations |
| Database | Supabase Postgres 17, pgvector (HNSW), pg_trgm, row-level security | Auth, storage, realtime, vectors in one place |
| Cache, streams | Redis 8 (RedisVL for semantic cache) | Streams for events and Thought Bus; fast caches |
| LLM access | OpenRouter (Chat Completions API, SSE) through our own thin client | One key, 300+ models, caching, reasoning controls, provider routing |
| Embeddings | OpenRouter embeddings endpoint (default `openai/text-embedding-3-small`, configurable) | Cheap; one gateway |
| Sandbox | Adapter: E2B (Firecracker microVM), Daytona (self-hostable), local Docker + gVisor for dev | Strong isolation choices |
| Docs parsing | pypdfium2 (fast text), pdfplumber (tables), Docling (layout, optional), RapidOCR (local OCR) | Fast first, rich later |
| File generation | python-docx, python-pptx, openpyxl/XlsxWriter, WeasyPrint (HTML to PDF), Typst (reports), matplotlib/Vega-Lite (charts), mermaid-cli (diagrams), LibreOffice headless (previews) | Mature, scriptable in sandbox |
| Frontend | Next.js 16, React 19, TypeScript, Zustand, Radix UI primitives, CSS variables (existing tokens) | Existing stack, accessible primitives |
| Markdown | react-markdown + remark-gfm + rehype-katex + Shiki | Math and code rendering |
| Editors and viewers | CodeMirror 6, pdf.js, custom slide and sheet viewers | Light and fast |
| Observability | OpenTelemetry traces and metrics, Langfuse (optional, self-hosted) for LLM traces, Sentry for errors | Debug and cost visibility |
| Auth | Supabase Auth (email, OAuth Google and GitHub) | Replaces v3 custom auth |
| Deploy | Docker images; Caddy (existing) or a managed platform; one region first | Simple |

## 6. Repository layout (target)

```text
backend/app/
  api/v1/            auth.py chats.py runs.py events.py files.py artifacts.py models.py skills.py mcp.py usage.py settings.py admin.py evals.py
  core/              config.py db.py redis.py security.py errors.py logging.py telemetry.py ids.py time.py
  llm/               client.py openrouter.py types.py pricing.py usage.py reasoning.py caching.py registry.py catalog_sync.py
  context/           builder.py layout.py compaction.py tokens.py history.py
  engine/            intake.py triage.py tiers.py controller.py state.py proposer.py strategies.py canonicalize.py
                     readout.py stopping.py voc.py deliberation.py synthesis.py escalation.py finalize.py
  engine/verifiers/  base.py exec_math.py exec_code.py format_checks.py citations.py judge.py consistency.py confidence.py fusion.py calibration.py
  engine/planner/    graph.py planner.py scheduler.py worker.py task_judge.py handoff.py approval.py
  bus/               thoughtbus.py ranking.py injection.py policies.py
  router/            pool.py coverage.py bandit.py stats.py clusters.py correlations.py
  skills/            library.py index.py retrieve.py loader.py validate.py
  tools/             registry.py schemas.py permissions.py executor.py builtin/*.py
  sandbox/           base.py e2b.py daytona.py docker_gvisor.py workspace.py
  mcp/               manager.py client.py auth.py catalog.py apps.py pinning.py
  files/             ingest.py detect.py extract_fast.py layout.py ocr.py chunk.py embed.py index.py retrieve.py cag.py card.py
  artifacts/         service.py types.py patch.py render.py export.py builders/{pdf,docx,pptx,xlsx,html,chart,diagram}.py
  memory/            facts.py ledger.py summaries.py recall.py (ported from v3)
  ledger/            meter.py reservations.py budgets.py reconcile.py
  evals/             harness.py datasets/ scorers/ baselines/ report.py
  workers/           run_worker.py ingest_worker.py cron.py
  prompts/hive/      role prompts (see specs/prompts)
skills/
  library/<category>/<skill-name>/SKILL.md
  _src/*.yaml        source catalog used to generate SKILL.md files
  _tools/            build_skills.py validate_skills.py
frontend/src/
  app/ components/{ui,chat,composer,artifacts,layout,settings} lib/ store/ styles/
specs/               these documents
```

## 7. Data ownership

| Data | Where | Retention |
|---|---|---|
| Users, chats, messages, runs, steps, artifacts metadata, files metadata, chunks, memories, usage | Postgres | Until user deletes; usage kept 13 months |
| Original files, generated files, artifact versions, sandbox workspace snapshots | Object storage | Until user deletes |
| Live events, Thought Bus, queues, locks, rate limits | Redis | Events 24 h after run end (archived to Postgres `run_events`), queues until consumed |
| Caches (semantic, exact, tool, embedding, parsed pages) | Redis (hot) + Postgres for parsed pages | TTL per cache (06 section 6) |
| Model catalog snapshot and model stats | Postgres | Versioned, kept |

## 8. Cross-cutting rules

1. **Determinism where possible:** sorted JSON keys, stable tool order, no timestamps in cached layers.
2. **Everything is an event:** if the user can see it, it is an event in `contracts/15-events.schema.json`.
3. **Every model call goes through the ledger:** reserve, call, reconcile. No exceptions (fixes audit L1 to L6).
4. **Outside text is data:** documents, web pages, tool results, MCP results, peer notes and skills from users never become instructions (17-security.md).
5. **Idempotent steps:** each engine step has a deterministic `step_key`; re-running a finished step returns the saved result.
