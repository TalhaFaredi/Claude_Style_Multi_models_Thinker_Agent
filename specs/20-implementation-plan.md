# 20. Implementation plan for the coding agent

How to use this file: build the phases in order. Each step lists **Goal, Depends on, Input, Output, Files, Functions, Inner steps, Cache and optimization, Tests, Done when**. Do not start a step before its dependencies pass their tests. Keep every module small (under about 300 lines); split by responsibility. All code is typed (Python: `mypy --strict` on new modules; TypeScript: `strict: true`). Read 02-architecture.md first for names and folders.

Global rules for every step:

1. No prompt text in Python or TypeScript: prompts live in `backend/app/prompts/hive/*.md` (copied from `specs/prompts/`).
2. Every model call goes through `llm.client` and the ledger. Every tool call goes through `tools.executor`.
3. Every user-visible change is an event defined in `specs/contracts/15-events.schema.json`.
4. Every new table or column comes from an Alembic migration matching `specs/contracts/13-data-model.sql`.
5. Every endpoint matches `specs/contracts/14-api.openapi.yaml`; CI diffs the generated OpenAPI against it.
6. Tests: unit tests with fakes (no network) for every function; integration tests with Postgres and Redis containers; live tests only behind `--live` and a spending cap.

---

## Phase P0. Foundations

### P0.1 Repository tooling

- **Goal:** one command to lint, type-check and test both projects.
- **Depends on:** none.
- **Input:** current repository.
- **Output:** `backend/pyproject.toml` (uv, ruff, mypy, pytest config), `frontend` ESLint + Prettier config, `.pre-commit-config.yaml`, GitHub Actions `ci.yml` with jobs `backend`, `frontend`, `contracts`, `skills`.
- **Files:** `backend/pyproject.toml`, `backend/uv.lock`, `.github/workflows/ci.yml`, `Makefile`.
- **Inner steps:** (1) move `requirements.txt` into `pyproject.toml` with pinned versions; (2) add ruff rules `E,F,I,B,UP,SIM,ASYNC,S` with line length 120; (3) mypy strict for `app/` new packages, legacy v3 modules excluded until ported; (4) `make check` runs ruff, mypy, pytest, `npm run typecheck`, `npm test`, contract checks.
- **Tests:** CI runs on a clean clone.
- **Done when:** `make check` passes on the main branch in CI under 10 minutes.

### P0.2 Configuration

- **Goal:** typed settings from environment variables and YAML files.
- **Depends on:** P0.1.
- **Input:** `.env`, `config/hive.yaml`, `config/roles.yaml`, `config/models.overlay.yaml` (copy from `specs/config/`).
- **Output:** `app.core.config.settings` (pydantic-settings) and `app.core.config.hive` (pydantic model of `hive.yaml`).
- **Files:** `backend/app/core/config.py`, `config/*.yaml`.
- **Functions:**
  ```python
  class Settings(BaseSettings):
      env: Literal["dev", "test", "prod"]
      database_url: PostgresDsn
      redis_url: RedisDsn
      openrouter_api_key: SecretStr
      supabase_url: AnyHttpUrl
      supabase_jwks_url: AnyHttpUrl
      storage_bucket: str = "thinker"
      usercontent_origin: AnyHttpUrl
      sandbox_provider: Literal["docker_gvisor", "e2b", "daytona"]
      e2b_api_key: SecretStr | None = None
      web_search_provider: Literal["exa", "brave", "tavily", "openrouter"] = "exa"
      web_search_api_key: SecretStr | None = None
      otel_endpoint: str | None = None
  def load_hive_config(path: Path) -> HiveConfig: ...
  ```
- **Inner steps:** validate at start; fail fast with a clear message for missing keys; `prod` refuses `docker_gvisor` sandbox.
- **Tests:** invalid YAML raises; defaults load; secrets never appear in `repr`.
- **Done when:** the app starts with only `.env` from `.env.example` filled.

### P0.3 Local infrastructure

- **Goal:** full stack on a laptop with `docker compose up`.
- **Depends on:** P0.2.
- **Output:** `docker-compose.dev.yml` with Supabase (or Postgres 17 + pgvector + GoTrue + storage-api), Redis 8, OpenTelemetry collector, Jaeger UI, sandbox runtime (Docker with `runsc`), api, engine, ingest, scheduler, web.
- **Files:** `docker-compose.dev.yml`, `infra/sandbox/Dockerfile` (template in 08 section 4), `infra/otel/collector.yaml`.
- **Tests:** `scripts/smoke_dev.sh` checks `/readyz`, creates a user, sends "hello" with a fake LLM (`LLM_FAKE=1`).
- **Done when:** smoke script passes from a clean machine in under 15 minutes (images cached).

### P0.4 Core libraries

- **Goal:** shared helpers used everywhere.
- **Depends on:** P0.1.
- **Files:** `core/ids.py`, `core/errors.py`, `core/logging.py`, `core/telemetry.py`, `core/time.py`, `core/jsonutil.py`.
- **Functions:**
  ```python
  def new_id(prefix: Literal["chat","msg","run","file","art","cand","ver","tool","llm","proj","skill","mcp"]) -> str  # ULID
  class AppError(Exception): code: str; http_status: int; user_message: str
  def stable_json(obj: Any) -> str   # sort_keys, compact, ensure_ascii=False (06 section 2 rule 3)
  def span(name: str, **attrs) -> ContextManager
  ```
- **Tests:** ids sortable by time and match the OpenAPI patterns; `stable_json` is byte-stable across dict orders.
- **Done when:** used by at least one module and tested.

---

## Phase P1. Data, auth, storage

### P1.1 Migrations

- **Goal:** database schema from `specs/contracts/13-data-model.sql`.
- **Depends on:** P0.3.
- **Output:** Alembic migrations `0001_extensions` ... `0012_evals`, each reversible.
- **Inner steps:** split the reference SQL by section; add `updated_at` triggers; create role `app_backend` with RLS enforced (not `bypassrls`); grant minimal privileges.
- **Tests:** upgrade from empty, downgrade to empty, upgrade again; RLS test: with `app.user_id` set to user A, selecting user B's chat returns nothing.
- **Done when:** migrations run in CI against Postgres 17 + pgvector.

### P1.2 Database session and repositories

- **Goal:** safe, typed data access.
- **Depends on:** P1.1.
- **Files:** `core/db.py`, `repos/*.py` (one per aggregate: chats, messages, runs, files, artifacts, memory, models, stats, skills, mcp, usage, evals).
- **Functions:**
  ```python
  @asynccontextmanager
  async def user_tx(user_id: UUID) -> AsyncIterator[AsyncSession]:   # SET LOCAL app.user_id
  async def system_tx() -> AsyncIterator[AsyncSession]:              # for jobs touching system tables only
  ```
- **Inner steps:** every repository function takes `user_id` explicitly and filters by it (defense in depth with RLS).
- **Cache and optimization:** connection pool 20 per process; statement timeout 15 s; prepared statements on.
- **Tests:** repository unit tests with a test database; a test asserting every repo query includes an owner filter (static check over SQLAlchemy statements).
- **Done when:** all repos covered by tests.

### P1.3 Authentication

- **Goal:** Supabase JWT on every request.
- **Depends on:** P1.2.
- **Files:** `core/security.py`, `api/v1/auth.py` (me, settings).
- **Functions:** `async def current_user(request) -> AuthUser` (FastAPI dependency; JWKS cached 10 minutes; checks `exp`, `aud`, disabled flag).
- **Inner steps:** database trigger creates `profiles` row on sign-up; `/v1/me` and `/v1/me/settings`.
- **Tests:** expired, wrong audience, tampered tokens rejected; settings validation.
- **Done when:** frontend can sign in and read `/v1/me`.

### P1.4 Storage service

- **Goal:** signed upload and download URLs; usercontent origin.
- **Depends on:** P1.3.
- **Files:** `core/storage.py`.
- **Functions:** `create_upload_url(path, mime, size) -> SignedUpload`, `create_download_url(path, ttl_s=600, disposition="attachment") -> str`, `put_bytes`, `get_bytes`, `delete_prefix`.
- **Inner steps:** path layout `users/{uid}/files/{file_id}/{name}`, `users/{uid}/artifacts/{art_id}/v{n}/...`, `workspaces/{chat_id}/...`.
- **Tests:** URL expiry; path traversal names rejected.
- **Done when:** a file can be uploaded and downloaded through signed URLs in dev.

### P1.5 Migration from v3

- **Goal:** keep existing users' data.
- **Depends on:** P1.2.
- **Files:** `backend/app/admin_migrate_v3.py`.
- **Inner steps:** read v3 SQLite (chats, messages, facts, files metadata, readings); map ids; copy originals to storage; mark parsed pages with `parser_version = 'v3'`.
- **Tests:** fixture v3 database migrates; counts match; facts history kept.
- **Done when:** a v3 export imports with no loss in a dry run.

---

## Phase P2. LLM layer

### P2.1 OpenRouter client v2

- **Goal:** one robust client for chat completions with streaming, tools, reasoning, caching and provider routing.
- **Depends on:** P0.2, P0.4.
- **Files:** `llm/types.py`, `llm/openrouter.py`, `llm/client.py`.
- **Functions:**
  ```python
  class ChatRequest(BaseModel):
      model: str; messages: list[Message]; tools: list[ToolSpecWire] = []
      max_tokens: int; temperature: float | None = None; seed: int | None = None
      reasoning: ReasoningParams | None = None     # {"effort": ...} or {"max_tokens": ...}, "exclude"
      response_format: dict | None = None
      logprobs: bool = False; top_logprobs: int | None = None
      cache_breakpoints: list[int] = []            # message indexes for explicit cache_control
      session_id: str | None = None
      provider: ProviderPrefs | None = None
      models_fallback: list[str] = []
      role: str; run_id: str | None; agent_id: str | None
  class ChatResult(BaseModel):
      text: str; tool_calls: list[ToolCallWire]; reasoning_text: str | None
      reasoning_details: list[dict] | None; finish_reason: str; model: str; provider: str | None
      usage: Usage; generation_id: str | None; logprobs: list[TokenLogprob] | None; ttft_ms: int; latency_ms: int
  async def complete(req: ChatRequest, *, on_delta: Callable[[Delta], Awaitable[None]] | None = None,
                     cancel: CancelToken | None = None) -> ChatResult
  ```
- **Inner steps:**
  1. Build the wire body: map `reasoning`, `provider`, `session_id`, `usage: {include: true}`, explicit `cache_control` on the breakpoint messages for providers that need it (registry `cache_mode`).
  2. Stream SSE with httpx (HTTP/2, connect timeout 10 s, read timeout 120 s between chunks); ignore comment lines; parse `choices[0].delta` content, `reasoning`, `reasoning_details`, `tool_calls` (accumulate by index); capture `usage` from the final chunk.
  3. Completion check: success requires a finish reason and usage; otherwise raise `IncompleteStream` (audit fix L6).
  4. Retries: on 408, 429, 5xx, connection errors: up to 2 retries with jittered exponential backoff (0.5 s, 1.5 s), then the next model in `models_fallback`; on 401/402 stop immediately with `ProviderAuthError` / `ProviderBillingError`. Before a retry, emit a reset for streamed text (`answer.reset` if it was user-visible) (audit fix L5).
  5. Cancellation: `CancelToken` closes the stream; record partial usage as estimated.
  6. Every attempt calls `ledger.reserve` before and `ledger.settle` after (P3.3).
- **Cache and optimization:** one shared `httpx.AsyncClient` per process with keep-alive (max 200 connections); gzip on.
- **Tests:** recorded SSE fixtures (normal, tool calls, reasoning, cut stream, 429 then success, 402); property test: accumulated tool-call arguments equal the joined fragments.
- **Done when:** fixture tests pass; one live smoke call per role model passes with `--live`.

### P2.2 Usage and pricing

- **Goal:** exact cost per call (04 M1).
- **Depends on:** P2.1, P2.3.
- **Files:** `llm/pricing.py`, `llm/usage.py`.
- **Functions:** `call_cost(model: ModelInfo, usage: Usage) -> Decimal`, `estimate_max_cost(model, req) -> Decimal` (input tokens via tokenizer estimate, tool schema tokens, full `max_tokens` at output price, cache write price), `async def fetch_generation_cost(generation_id) -> Decimal | None`.
- **Tests:** table tests from 04 M1 and M2 examples (must reproduce $0.00147 and the 70.2% saving).
- **Done when:** ledger uses these functions.

### P2.3 Model registry and catalog sync

- **Goal:** live catalog with overlay and price history.
- **Depends on:** P1.2.
- **Files:** `llm/registry.py`, `llm/catalog_sync.py`, `config/models.overlay.yaml`.
- **Functions:** `async def sync_catalog() -> SyncReport` (GET `/api/v1/models`, upsert `models`, write `model_prices` when prices change, mark missing as unavailable), `def get(model_id) -> ModelInfo`, `def eligible(role, needs: Capabilities, max_price: Decimal | None) -> list[ModelInfo]`.
- **Cache and optimization:** in-process cache refreshed on `models.catalog_version` change (Redis pub/sub `models:changed`).
- **Tests:** fixture catalog JSON; unknown price not selectable; overlay merges; deprecated slug mapping.
- **Done when:** `/v1/models` returns the catalog with capabilities and status.

### P2.4 Reasoning budget

- **Goal:** right amount of thinking, never empty answers (06 section 4, 04 M10).
- **Depends on:** P2.3.
- **Files:** `llm/reasoning.py`.
- **Functions:** `budget_for(model, cluster_id, value_usd, tier) -> int`, `request_params(model, budget, answer_kind) -> tuple[ReasoningParams | None, int]` (returns reasoning params and `max_tokens`), `on_empty_answer(model, effort) -> RetryPlan`.
- **Tests:** examples A, B, C from 04 M10 (17,270 / 3,200 / 6,016 tokens within 1%); effort-only mapping; mandatory reasoning never sends `none`; Anthropic `max_tokens > budget`.
- **Done when:** proposers use it.

### P2.5 Embeddings

- **Goal:** cached embeddings for queries, chunks, skills.
- **Depends on:** P2.1.
- **Files:** `llm/embeddings.py`.
- **Functions:** `async def embed(texts: list[str], model: str | None = None) -> list[np.ndarray]` (batches of 128; Redis cache `cache:emb:{model}:{sha}` as float16 bytes).
- **Tests:** cache hit avoids network; batch splitting; dimension check against DB column (1536).
- **Done when:** triage, skills and files use it.

---

## Phase P3. Context, ledger, events, runs

### P3.1 Prompt registry v2

- **Goal:** load role prompts with placeholders and versions.
- **Depends on:** P0.4.
- **Files:** `prompts/__init__.py` (port v3 loader), `prompts/hive/*.md` (from `specs/prompts/`).
- **Functions:** `render(name: str, **values) -> str`, `version(name) -> str` (sha256 of file), `catalog() -> list[PromptInfo]`.
- **Tests:** missing placeholder raises; every prompt file renders with its documented placeholders (`tests/test_prompts.py` parses the header comment listing placeholders).
- **Done when:** `GET /v1/prompts` (the v3 prompt viewer, kept for transparency) lists v4 prompts with versions.

### P3.2 Context builder (cache-aligned)

- **Goal:** build messages in layers L0..L6 (06 section 2).
- **Depends on:** P3.1, P2.3.
- **Files:** `context/layout.py`, `context/builder.py`, `context/history.py`, `context/compaction.py` (port v3), `context/tokens.py`.
- **Functions:**
  ```python
  @dataclass(frozen=True)
  class BuiltContext:
      messages: list[Message]; breakpoints: list[int]; prefix_hash: str; tokens: int
  async def build(run: RunCtx, *, role: str, model: ModelInfo, task_card: str,
                  strategy: str | None = None, skills_shortlist: list[SkillCard] = [],
                  preloaded_skills: list[str] = [], peer_notes: str = "",
                  include_history: bool = True, include_documents: bool = True) -> BuiltContext
  ```
- **Inner steps:** L0 `core_system.md`; L1 tool schemas sorted, `stable_json`; L2 skills header; L3 project instructions + memory snapshot + documents (CAG) + summaries; L4 history (append-only); L5 role card + strategy + shortlist + preloaded skill bodies + peer notes + date + budget hint; L6 task card or user message. Compute `prefix_hash = sha256(L0..L4)`. Fit check against the model context; compact if needed (block compaction at stable boundaries).
- **Tests:** two roles on the same model produce identical bytes for L0..L4 (golden test); adding a turn changes only the tail; date never appears before L5.
- **Done when:** proposers, workers and judges build context only through this module.

### P3.3 Cost ledger

- **Goal:** reservations and settlement (06 section 8).
- **Depends on:** P2.2, P1.2.
- **Files:** `ledger/reservations.py` (Lua scripts), `ledger/meter.py`, `ledger/budgets.py`, `ledger/reconcile.py`.
- **Functions:** `async def reserve(run_id, amount) -> Reservation` (raises `BudgetExceeded`), `async def settle(res, actual: Decimal, source: CostSource)`, `async def release(res)`, `async def run_totals(run_id) -> Totals`.
- **Inner steps:** Lua script checks `spent + reserved + amount <= cap` atomically for run and month keys; settle moves amounts; reconcile job (18 section 4).
- **Tests:** concurrency test: 50 parallel reservations never exceed the cap (audit L1); reasoning tokens included in estimates (L2); housekeeping charged to the run (L3).
- **Done when:** every LLM and paid tool call passes through it.

### P3.4 Events to the UI

- **Goal:** reliable event stream with resume.
- **Depends on:** P1.3.
- **Files:** `engine/events.py`, `api/v1/events.py`.
- **Functions:** `async def emit(run_id, type, data) -> str` (validates against the JSON schema in dev and test, `XADD ev:{run_id}`), SSE endpoint reading with `XREAD BLOCK 15000` from `Last-Event-ID`, heartbeat every 15 s, ends after a terminal event; archive job to `run_events`.
- **Tests:** reconnect with `Last-Event-ID` gets no duplicates and no gaps; schema validation rejects bad payloads in tests.
- **Done when:** frontend demo receives events for a fake run.

### P3.5 Run lifecycle

- **Goal:** message to run to worker, with stop, approval, permission and resume.
- **Depends on:** P3.3, P3.4.
- **Files:** `api/v1/chats.py`, `api/v1/runs.py`, `workers/run_worker.py`, `engine/run.py`, `engine/checkpoints.py`.
- **Functions:**
  ```python
  async def send_message(user, chat_id, req: SendMessageRequest, idem_key: str | None) -> SendMessageResponse
  async def run_job(ctx, run_id: str) -> None                   # arq job
  async def step(run: RunCtx, key: str, fn: Callable[[], Awaitable[T]]) -> T   # idempotent checkpoint
  async def wait_control(run_id, kinds: set[str], timeout_s: float) -> ControlMsg | None
  ```
- **Inner steps:** one active run per chat (409 otherwise); budget check; enqueue; worker heartbeats every 10 s (`runs.heartbeat_at`); a watchdog requeues runs with stale heartbeats (> 60 s) to resume from checkpoints; Stop sets a cancel token that propagates to all agents and saves partial results.
- **Tests:** kill a worker mid-run, another resumes and completes without repeating finished steps; stop during proposals keeps partial candidates and returns a partial answer.
- **Done when:** end-to-end fake run passes resume and stop tests.

---

## Phase P4. Tools, sandbox, MCP

### P4.1 Tool registry and executor

- **Goal:** one safe path for every tool (08 sections 1 to 3).
- **Depends on:** P3.3, P3.4.
- **Files:** `tools/schemas.py`, `tools/registry.py`, `tools/permissions.py`, `tools/executor.py`.
- **Functions:** `register(spec: ToolSpec, handler: ToolHandler)`, `offered(run, role) -> list[ToolSpec]`, `async def execute(run, agent_id, call: ToolCallWire) -> ToolResultWire`.
- **Inner steps:** JSON-schema validation (jsonschema, draft 2020-12); allow-list check; permission (auto, ask via `permission.request` and `wait_control`, deny); cache; timeout; output offloading over `max_output_tokens`; peer-note piggyback (P7.5 hook); `tool_calls` row; events.
- **Tests:** unknown or not-offered tool refused (audit L4); ask flow with allow and deny; offloading creates a workspace file and returns a preview.
- **Done when:** built-in tools register through it.

### P4.2 Sandbox adapters

- **Goal:** isolated code execution (08 section 4).
- **Depends on:** P0.3.
- **Files:** `sandbox/base.py`, `sandbox/docker_gvisor.py`, `sandbox/e2b.py`, `sandbox/daytona.py`, `sandbox/workspace.py`, `infra/sandbox/Dockerfile`.
- **Functions:** the `Sandbox` protocol (08 section 4); `async def get_sandbox(chat_id) -> SandboxHandle` (create or resume, pool of warm sandboxes for latency: keep 2 pre-created per engine process).
- **Inner steps:** sync `/workspace` from storage on resume and back after each turn (changed files only, by hash); resource limits; egress rules.
- **Tests:** timeout kills the process; network to 169.254.169.254 blocked; files persist across turns; parallel execs isolated between chats.
- **Done when:** `code_exec` runs Python, Node and Bash in dev (gVisor) and with E2B keys in staging.

### P4.3 Built-in tools, batch 1

- **Goal:** web_search, web_fetch, code_exec, file_read, file_write, file_edit, file_list, calculator, ask_user, todo_write.
- **Depends on:** P4.1, P4.2.
- **Files:** `tools/builtin/web.py`, `tools/builtin/code.py`, `tools/builtin/files.py`, `tools/builtin/calc.py`, `tools/builtin/ask.py`, `tools/builtin/todo.py`.
- **Inner steps:** web_fetch converts HTML with readability + markdownify, strips scripts and hidden text, max 200 KB, respects robots.txt, blocks private IPs; file_edit requires a unique `old_string`; ask_user emits `clarify.request` and pauses.
- **Cache and optimization:** web_search 1 h, web_fetch 24 h, code by hash (deterministic flag).
- **Tests:** each tool with fakes; SSRF tests for web_fetch.
- **Done when:** a fake agent can research and compute with these tools.

### P4.4 Built-in tools, batch 2

- **Goal:** artifact_create, artifact_update, artifact_render_check, chart_render, diagram_render, convert_file, browser, transcribe, image_view, memory_search, memory_write, schedule_task, doc_ask, file_search, load_skill, search_skills, skill_resource, share_insight, checkpoint, consult_hive.
- **Depends on:** P4.1, P5.3 (skill tools), P8.4 (file tools), P9.1 (artifact tools), P7.5 (bus tools). Build stubs first, wire real handlers when the dependency lands.
- **Tests:** contract tests per tool (schema, permission class, output shape).
- **Done when:** all tools listed in 08 section 2 are registered.

### P4.5 MCP client manager

- **Goal:** connect remote MCP servers using spec 2026-07-28 (08 section 5).
- **Depends on:** P4.1, P1.2.
- **Files:** `mcp/client.py`, `mcp/manager.py`, `mcp/auth.py`, `mcp/pinning.py`, `mcp/apps.py`, `mcp/catalog.py`, `api/v1/mcp.py`.
- **Functions:** `async def connect(user, url) -> ConnectResult`, `async def list_tools(server) -> list[ToolSpec]`, `async def call_tool(server, name, args, ctx) -> ToolResultWire` (handles `resultType = input_required`, Tasks polling, Apps resources), `def pin_hash(tool) -> str`.
- **Inner steps:** OAuth 2.1 + PKCE + CIMD client id; validate `iss`; encrypt tokens; refresh; namespace tools; pin checks block changed tools; per-server rate limit.
- **Tests:** a local test MCP server (Python SDK) with tools, a task that needs polling, an elicitation, and a changed description; OAuth flow against a mock authorization server.
- **Done when:** GitHub and Google Drive connectors work in staging.

---

## Phase P5. Skills

### P5.1 Library build in CI

- **Goal:** the 319 skills validated on every commit.
- **Depends on:** P0.1.
- **Files:** `skills/_tools/build_skills.py`, `skills/_tools/validate_skills.py` (provided), CI job `skills`.
- **Tests:** validator fails on bad name, long description, folder mismatch, missing sections, duplicate names.
- **Done when:** CI builds and validates the library.

### P5.2 Indexer and retrieval

- **Goal:** shortlist and preload (09 sections 4 and 5).
- **Depends on:** P2.5, P1.2.
- **Files:** `skills/library.py`, `skills/index.py`, `skills/retrieve.py`.
- **Functions:** `async def index_all() -> IndexReport`, `async def shortlist(query, triage, role, k=8) -> list[SkillCard]`, `def should_preload(cards) -> SkillCard | None`.
- **Cache and optimization:** index only changed skills (body hash); shortlist cached per (query hash, role) for 10 minutes.
- **Tests:** trigger eval (09 section 6) with targets top-3 recall >= 95%, top-1 false trigger <= 5%.
- **Done when:** trigger eval passes in CI using a fixed embedding fixture.

### P5.3 Skill tools and usage logging

- **Goal:** `load_skill`, `search_skills`, `skill_resource`; `skill_usage` rows.
- **Depends on:** P5.2, P4.1.
- **Inner steps:** max 2 active skills and 4,000 tokens; `allowed-tools` and `tools` metadata extend the allow-list only within user permissions; tier-hint raises the tier floor.
- **Tests:** third skill load returns a warning; resource paths cannot escape the skill folder.
- **Done when:** a proposer loads `calculus` for a calculus question in an integration test.

### P5.4 User and project skills

- **Goal:** upload, validate, enable (09 section 7).
- **Depends on:** P5.3, P1.4.
- **Tests:** zip slip rejected; oversized skill rejected; user skill cannot override system skill names.
- **Done when:** upload via `/v1/skills` works and the skill appears in retrieval for that user only.

---

## Phase P6. HIVE engine v1

### P6.1 Intake and triage

- **Goal:** `TriageResult` in under 300 ms typical (03 section 4.1).
- **Depends on:** P2.5, P3.2.
- **Files:** `engine/intake.py`, `engine/triage.py`, `engine/triage_rules.py`, `router/clusters.py`.
- **Functions:**
  ```python
  async def intake(run: RunCtx) -> RunInput                    # safety screen, attachments, language detect
  def rule_features(text: str, files: list[FileInfo]) -> RuleFeatures
  async def triage(inp: RunInput) -> TriageResult
  def nearest_cluster(vec: np.ndarray) -> tuple[int, float]    # cluster id, cosine
  ```
- **Inner steps:** rules; embedding kNN over labeled exemplars (table `triage_exemplars`, seeded from benchmark dev items and skill `ask` examples: about 2,000 rows); small model only below confidence 0.7 (`prompts/hive/triage.md`, JSON schema enforced with `response_format`); combine difficulty formula; emit `run.triage`.
- **Bootstrap clusters:** before P11 exists, cluster the exemplars with k-means (K = 64) offline and store `query_clusters` version 1.
- **Cache and optimization:** `cache:triage:{sha}` 7 days; embeddings cached.
- **Tests:** 200 labeled messages: domain accuracy >= 85%, verifiability accuracy >= 85%, answer_type >= 85%; p50 latency < 300 ms with warm caches.
- **Done when:** targets met on the fixture set.

### P6.2 Tier policy and value

- **Goal:** `TierDecision` from mode, triage and budget (03 section 4.2).
- **Depends on:** P6.1.
- **Files:** `engine/tiers.py`.
- **Functions:** `decide_tier(triage, mode, user_settings, budget) -> TierDecision`, `value_usd(mode, triage) -> float`.
- **Tests:** table-driven tests covering every row of the policy table; user cap always respected; Fast never above T2.
- **Done when:** estimate endpoint (`/v1/estimate`) returns tier and cost range using it.

### P6.3 Proposer and strategies

- **Goal:** produce `Candidate`s from (model, strategy, effort) arms (03 section 4.3).
- **Depends on:** P2.1, P2.4, P3.2, P4.3, P5.3.
- **Files:** `engine/proposer.py`, `engine/strategies.py`, `engine/contracts.py` (output parsing).
- **Functions:**
  ```python
  async def propose(run: RunCtx, arm: Arm, *, phase: Literal["propose", "deliberate"] = "propose",
                    extra_evidence: str = "") -> Candidate
  async def launch_wave(run: RunCtx, arms: list[Arm]) -> list[asyncio.Task[Candidate]]
  def parse_final(text: str, answer_type: str) -> str | None
  ```
- **Inner steps:** build context (role `proposer`, strategy card from `prompts/hive/proposer.md`), allow tools for `pot` and `retrieve_first`; tool loop (max 8 turns for proposers); parse `FINAL:`; summary of at most 120 tokens taken from the model's own last paragraph (no extra call) or via a cheap summarizer when missing; emit `agent.*` and `candidate.added`; **warm-then-fan-out** for same-model arms: start the first, start the rest after its first token (04 M2).
- **Tests:** fake LLM returns scripted outputs; parsing for every answer type; cancellation mid-stream records partial usage.
- **Done when:** T2 works end to end with a real model in `--live`.

### P6.4 Canonicalization

- **Goal:** cluster answers (03 section 4.4).
- **Depends on:** P0.4.
- **Files:** `engine/canonicalize.py`.
- **Functions:** `canonical_key(answer: str, answer_type: str, context: CanonContext) -> str`, `equivalent(a, b, answer_type) -> bool`.
- **Inner steps:** numbers (decimal parsing, fractions, percent, scientific notation, units via pint), expressions (sympy parse with timeouts 2 s in a subprocess, fallback numeric sampling), choices (letter extraction from "(B)", "B.", "Answer: b"), short text normalization; code behavior signatures computed later by the code verifier.
- **Tests:** 300 equivalence cases (including "1/2" vs "0.5", "x^2+2x+1" vs "(x+1)^2", "B" vs "(b)", "12 km" vs "12000 m").
- **Done when:** all cases pass.

### P6.5 Verifiers

- **Goal:** the verifier set in 03 section 4.5 with calibration defaults.
- **Depends on:** P4.2, P6.4, P2.1.
- **Files:** `engine/verifiers/*.py`.
- **Functions:** each verifier implements `applies`, `cost_estimate`, `run`; `async def run_free(state, cand)`; `async def run_paid(state, cand, verifier_id)`.
- **Inner steps:**
  - `format`: schema and regex checks from triage constraints.
  - `consistency`: vote share per cluster.
  - `confidence`: mean logprob of the final-answer span when available.
  - `exec_math`: ask a cheap model (different family than the author) for a short independent Python program (`prompts/hive/verifier_program.md`), run in sandbox, compare canonical keys; plus constraint checks.
  - `back_substitute`: when equations are parsed, substitute the answer with sympy.
  - `exec_code`: run provided tests; generate 8 tests with a different-family model (`prompts/hive/test_writer.md`), run all candidates, compute pass rates and behavior signatures; ruff and mypy or tsc.
  - `judge_pairwise`, `judge_rubric`: `prompts/hive/judge.md`, both orders for pairwise, JSON output.
  - `citations`, `grounding`: fetch and check (`prompts/hive/claim_check.md`).
  - `render`: delegate to artifact render check (P9.2).
  - Seed `verifier_calibration` with defaults (a = 0.7, b = 0.3) except exec verifiers (a = 0.95, b = 0.05 to be replaced by measured values in P11.3).
- **Tests:** each verifier with fixtures; judge never shares family with author (property test).
- **Done when:** verifiers run on the dev replay store.

### P6.6 Readout and fusion

- **Goal:** choose the answer with calibrated probability (03 section 4.6, 04 M6).
- **Depends on:** P6.5.
- **Files:** `engine/readout.py`, `engine/verifiers/fusion.py`, `engine/synthesis.py`.
- **Functions:** `posterior(state) -> dict[str, float]`, `final(state) -> FinalAnswer`, `readout_code(state)`, `readout_long_text(state)`, `controlled_patch(best, others, verifications) -> str`.
- **Tests:** the worked example of 04 M6 (P = 0.69 with kappa 0.7); independence groups count once; "none" option wins when all clusters have failing exec checks.
- **Done when:** readout matches hand-computed expectations on 50 fixture states.

### P6.7 Stopping and VOC

- **Goal:** adaptive stop and action choice (04 M7, M8).
- **Depends on:** P6.6.
- **Files:** `engine/stopping.py`, `engine/voc.py`.
- **Functions:** `p_leader_beats_second(a: float, b: float) -> float` (scipy `betainc`), `confident(state) -> bool`, `enumerate_actions(state, queue) -> list[Action]`, `expected_gain(state, action) -> float` (table lookup with fallback defaults), `net(action, V) -> float`.
- **Tests:** the M7 table values (0.875, 0.938, 0.813, 0.891, 0.938, 0.855, 0.910); M8 example chooses the unit tests.
- **Done when:** controller uses them.

### P6.8 Controller

- **Goal:** the VOC loop with parallel first wave (03 section 4.7).
- **Depends on:** P6.3, P6.7, P3.5.
- **Files:** `engine/controller.py`, `engine/state.py`, `engine/finalize.py`.
- **Functions:** `async def hive_solve(run: RunCtx) -> FinalAnswer`, `async def single_solve(run) -> FinalAnswer` (T1, T2 with escalation to T3 on failed checks), `async def finalize(run, answer) -> None`.
- **Inner steps:** event-driven loop with `asyncio.wait(FIRST_COMPLETED)`; every action is a checkpointed step (`step()` from P3.5); stop broadcast and cancellation; final formatting only when needed (if the chosen candidate already meets the answer style, no extra call); write `engine_decisions` rows; emit readout events.
- **Cache and optimization:** exact and semantic caches checked before tier work for eligible queries (P6.12).
- **Tests:** scripted fake models: agreement after 3 proposals stops (no 4th call); disagreement triggers paid verifier; budget stop returns best answer with a low-confidence note.
- **Done when:** T1 to T3 pass end-to-end tests with fakes and a live smoke test.

### P6.9 Durable steps and resume

- **Goal:** crash-safe runs.
- **Depends on:** P6.8.
- **Inner steps:** step keys are deterministic (`propose:{model}:{strategy}:{n}`, `verify:{cand}:{verifier}`); results stored in `run_steps.output`; on resume, finished steps return stored results; in-flight steps are re-executed (idempotent by key).
- **Tests:** chaos test kills the worker at random points 50 times; final answers identical to uninterrupted runs with the same fake outputs.
- **Done when:** chaos test passes.

### P6.10 Cross-examination and escalation

- **Goal:** targeted deliberation and referee (03 sections 4.8 and 4.9).
- **Depends on:** P6.8.
- **Files:** `engine/deliberation.py`, `engine/escalation.py`.
- **Functions:** `should_cross_examine(state) -> bool`, `async def cross_examine(state) -> list[Candidate]`, `async def escalate(state) -> Candidate`.
- **Inner steps:** decisive checks returned by authors are executed in the sandbox and added as verifier group `crossexam_exec`; max 2 rounds.
- **Tests:** scripted case where a minority answer is correct and recovered; case where cross-exam is skipped because VOC is negative.
- **Done when:** T4 passes end-to-end tests.

### P6.11 Replay store and simulator

- **Goal:** cheap research loop and gate G1 (03 section 8, 19 section 6).
- **Depends on:** P6.5, P12.1 (dataset loaders; build the minimal loader first).
- **Files:** `evals/replay/store.py`, `evals/replay/simulate.py`.
- **Functions:** `async def build_store(suite_id, arms, verifiers) -> StoreReport`, `def simulate(policy: PolicyConfig, store) -> SimResult` (accuracy, cost, tokens per item, decisions).
- **Tests:** simulator reproduces live controller decisions on 30 items exactly (same stored outputs).
- **Done when:** first Pareto curves on dev splits are produced; run gate G1.

### P6.12 Answer caches

- **Goal:** exact and semantic caches (06 section 6, 04 M14).
- **Depends on:** P2.5.
- **Files:** `context/semantic_cache.py`.
- **Functions:** `lookup(norm_text, mode, family) -> CachedAnswer | None`, `store(...)`, `eligible(triage, run) -> bool`.
- **Tests:** never caches personal or time-sensitive queries; entity mismatch blocks a near-duplicate hit ("capital of Austria" vs "capital of Australia").
- **Done when:** hit and false-hit rates are logged.

---

## Phase P7. Planner and Thought Bus

### P7.1 TaskGraph

- **Goal:** plan data model with validation and patches (03 section 4.10).
- **Depends on:** P1.2.
- **Files:** `engine/planner/graph.py`.
- **Functions:** `validate(graph) -> list[str]` (no cycles, dependencies exist, every task has `done_when`), `apply_patch(graph, ops: list[PatchOp]) -> TaskGraph`, `ready_tasks(graph) -> list[Task]`, `critical_path(graph, est) -> float` (04 M11).
- **Tests:** cycle detection; patch ops; M11 example equals 70 s.
- **Done when:** used by the planner.

### P7.2 Planner

- **Goal:** rolling-wave plans with approval.
- **Depends on:** P7.1, P6.8.
- **Files:** `engine/planner/planner.py`, `engine/planner/approval.py`.
- **Functions:** `async def make_plan(run) -> TaskGraph`, `async def replan(run, graph, judge_note) -> list[PatchOp]`, `needs_approval(graph, estimate, settings) -> bool`.
- **Inner steps:** `prompts/hive/planner.md` with JSON schema output; estimate cost per task from arm stats; approval gate via `plan.proposed` and control `approve_plan` / `edit_plan` with version checks (v3 rules).
- **Tests:** stale version approval rejected; edit produces a new version and waits again.
- **Done when:** plan approval flows in the UI.

### P7.3 Scheduler and workers

- **Goal:** parallel task execution with fresh contexts.
- **Depends on:** P7.2, P4.4.
- **Files:** `engine/planner/scheduler.py`, `engine/planner/worker.py`.
- **Functions:** `async def run_cycle(run, graph) -> CycleResult`, `async def run_worker(run, task) -> TaskResult`.
- **Inner steps:** `max_parallel` workers; worker context = worker prompt + task card + input references + skill shortlist; tool loop max 25 turns; outputs written to workspace or artifacts; `TaskResult` JSON contract; `consult_hive` available.
- **Tests:** two independent tasks run in parallel; dependent task waits; worker turn limit enforced.
- **Done when:** a three-task research plan completes with fakes.

### P7.4 Task checks, cycle judge, handoff

- **Goal:** keep long runs on track.
- **Depends on:** P7.3.
- **Files:** `engine/planner/task_judge.py`, `engine/planner/handoff.py`.
- **Functions:** `async def check_task(run, task, result) -> TaskCheck`, `async def judge_cycle(run, graph) -> JudgeDecision`, `def handoff_doc(run, graph) -> str`.
- **Inner steps:** executable `done_when` checks when possible (file exists, slide count, tests pass); otherwise task judge from another family; fresh planner context every 5 cycles from `handoff.md`; sub-planners for milestones with more than 8 tasks.
- **Tests:** judge decides `replan` on a failed task; `done` when criteria met; handoff contains goal, decisions, plan, open issues.
- **Done when:** a 10-slide deck task completes with a real model in `--live` within budget.

### P7.5 Thought Bus

- **Goal:** sharing between agents (07).
- **Depends on:** P4.1, P2.5.
- **Files:** `bus/thoughtbus.py`, `bus/ranking.py`, `bus/injection.py`, `bus/policies.py`.
- **Functions:** `async def publish(run_id, insight: Insight) -> str`, `async def deliver(run_id, agent_id, task_embedding) -> str` (returns the `<peer_notes>` block), `def allowed(insight, phase) -> bool`, `async def broadcast_stop(run_id, task_id)`.
- **Inner steps:** tools `share_insight` and `checkpoint`; executor hook appends notes to tool results; ranking formula and limits from 07 section 6; sanitizer; archive to `bus_insights`.
- **Tests:** evidence-only phase blocks candidates; delivery limits; stop broadcast cancels a fake agent within 10 s; notes never placed before L4 (cache test).
- **Done when:** ablation switch exists (`bus.mode = off | evidence | full`) for gate G2.

---

## Phase P8. Files

### P8.1 Upload and detect

- **Goal:** signed upload and fast detection (10 section 2).
- **Depends on:** P1.4.
- **Files:** `api/v1/files.py`, `files/detect.py`.
- **Functions:** `async def create_file(user, req) -> FileUpload` (dedupe by sha256 when given), `async def detect(file_id) -> Detection`.
- **Tests:** MIME sniff overrides extension; size limits; dedupe returns `upload_url = null`.
- **Done when:** upload and detect under 300 ms for a 10 MB PDF (excluding upload time).

### P8.2 Fast text and OCR

- **Goal:** `ready_fast` quickly.
- **Depends on:** P8.1.
- **Files:** `files/extract_fast.py`, `files/ocr.py` (port v3 RapidOCR), `workers/ingest_worker.py`.
- **Functions:** `async def fast_text(file) -> list[PageText]` (process pool, 8 workers), `async def ocr_pages(file, pages) -> list[PageText]`.
- **Cache and optimization:** `file_pages` content-addressed by (sha256, parser_version).
- **Tests:** 50-page fixture under 2.5 s on the CI runner; scanned fixture marks weak pages.
- **Done when:** targets in 10 section 1 are met on fixtures.

### P8.3 Enrichment

- **Goal:** tables, card, chunks, embeddings, full-text index.
- **Depends on:** P8.2, P2.5.
- **Files:** `files/layout.py`, `files/card.py`, `files/chunk.py`, `files/embed.py`, `files/index.py`.
- **Tests:** tables keep header rows; chunks never split small tables; context headers present; embeddings batched.
- **Done when:** status reaches `ready` for all fixture types.

### P8.4 CAG, RAG and citations

- **Goal:** answer file questions fast and grounded (10 sections 3 to 6).
- **Depends on:** P8.3, P3.2.
- **Files:** `files/cag.py`, `files/retrieve.py`, `tools/builtin/doc_tools.py`.
- **Functions:** `choose_mode(doc_tokens, model, task_type) -> Literal["cag","cag_then_rag","rag"]`, `async def retrieve(query, chat_id, k=8) -> list[ChunkHit]`, `async def doc_ask(...)`.
- **Tests:** 04 M15 break-even (40,000 tokens with r = 0.1, K = 4,000); v3 PDF fixtures (20 PDFs, 40 assertions) still pass with correct page citations.
- **Done when:** v3 file acceptance suite passes on v4.

### P8.5 Other formats

- **Goal:** DOCX, PPTX, XLSX, CSV, HTML, images, audio.
- **Depends on:** P8.3.
- **Tests:** one fixture per type; spreadsheet available to `code_exec` as a file path.
- **Done when:** all fixtures reach `ready` with sensible cards.

---

## Phase P9. Artifacts and generation

### P9.1 Artifact service

- **Goal:** create, version, patch, store, emit (11 sections 1 and 2).
- **Depends on:** P1.4, P3.4.
- **Files:** `artifacts/service.py`, `artifacts/types.py`, `artifacts/patch.py`, `api/v1/artifacts.py`.
- **Functions:** `async def create(run, type, title, content|file) -> Artifact`, `async def update(art_id, mode, content|edits, base_version) -> ArtifactVersion`, `async def stream_delta(art_id, text)`.
- **Tests:** patch with non-unique `old` fails clearly; base version conflict returns 409; streaming deltas assemble the same content.
- **Done when:** a markdown artifact streams into the panel in the demo.

### P9.2 Builders and render checks

- **Goal:** PDF, DOCX, PPTX, XLSX, HTML, React, chart, diagram builders with checks and previews (10 section 7).
- **Depends on:** P9.1, P4.2.
- **Files:** `artifacts/builders/*.py`, `artifacts/render.py`, sandbox scripts under `infra/sandbox/builders/`.
- **Inner steps:** builders run in the sandbox; LibreOffice converts to PDF for previews; pdftoppm makes PNG thumbnails; HTML and React rendered in headless Chromium, console errors collected; PPTX overflow detection by rendering and checking text boxes; XLSX formulas recalculated in LibreOffice and scanned for errors.
- **Tests:** golden builds per type; deliberately broken inputs produce useful errors.
- **Done when:** the four Office types and HTML pass golden tests.

### P9.3 Export, share, usercontent

- **Goal:** downloads and share links on the separate origin (11 sections 5 and 6).
- **Depends on:** P9.2.
- **Tests:** CSP headers present; iframe cannot read parent cookies (Playwright test); revoked share returns 404.
- **Done when:** security tests pass.

---

## Phase P10. Frontend

### P10.1 Tokens, fonts, base components

- **Goal:** the design system in code (16 sections 1 to 5).
- **Depends on:** P0.1.
- **Files:** `frontend/src/styles/tokens.css` (extend), `frontend/src/app/fonts/` (add JetBrains Mono), `frontend/src/components/ui/{Button,IconButton,Input,Textarea,Switch,Segmented,Tooltip,Popover,Menu,Dialog,Toast,Tabs,Badge,Chip,Spinner,Skeleton,Avatar,Kbd,ScrollArea,Resizable}.tsx`.
- **Inner steps:** Radix primitives styled with CSS modules; Storybook-like gallery page `/dev/ui` (dev only) with every state.
- **Tests:** vitest + Testing Library for behavior (keyboard, aria); Playwright visual snapshots of `/dev/ui` in light and dark; axe-core zero violations.
- **Done when:** every component in 16 section 5 exists with all states.

### P10.2 App shell and auth

- **Goal:** sidebar, top bar, routing, sign-in.
- **Depends on:** P10.1, P1.3.
- **Files:** `components/layout/{AppShell,Sidebar,TopBar,SplitPane}.tsx`, `app/(auth)/*`, `lib/auth.ts` (Supabase client), `app/app/[[...chat]]/page.tsx`.
- **Tests:** keyboard shortcuts; responsive drawer below 1024 px; auth redirect.
- **Done when:** a signed-in user sees chats and can create one.

### P10.3 Chat view and composer

- **Goal:** messages, Markdown, code, citations, composer (16 sections 5.4 to 5.9).
- **Depends on:** P10.2.
- **Files:** `components/chat/{MessageList,UserMessage,AssistantMessage,Markdown,CodeBlock,CitationChip,ActionRow}.tsx`, `components/composer/{Composer,ModeSelector,ToolsMenu,CostPill,SendButton,FileChip,DropOverlay}.tsx`.
- **Cache and optimization:** incremental Markdown parse of the last block; 50 ms flush; list virtualization over 200 messages.
- **Tests:** streaming fixture renders without layout shift; Enter and Shift+Enter; paste of files; estimate pill debounce.
- **Done when:** the e2e "ask a question, see a streamed answer with citations" passes against a fixture API.

### P10.4 Run store, SSE, Thinking panel, plan widget, inline cards

- **Goal:** show how answers are made (16 sections 7 and 8).
- **Depends on:** P10.3, P3.4.
- **Files:** `lib/sse.ts`, `lib/events.ts` (generated types), `store/run.ts` (`reduceRunEvent`), `components/chat/{ThinkingPanel,AgentLane,ReadoutCard,VerifierBadge,TeamBoard,PlanWidget,PermissionCard,ClarifyCard,BudgetCard,ErrorCard}.tsx`.
- **Tests:** reducer unit tests with recorded event sequences for T1, T3 (with stop), T4 (cross-exam), T5 (plan approval, replan); reconnect with `Last-Event-ID`.
- **Done when:** all recorded sequences render correctly and match snapshots.

### P10.5 Artifact panel and viewers

- **Goal:** right-side panel (11, 16 section 9).
- **Depends on:** P10.4, P9.3.
- **Files:** `components/artifacts/{ArtifactPanel,ArtifactHeader,VersionSelector}.tsx`, `components/artifacts/viewers/{Markdown,Code,Html,React,Svg,Mermaid,Chart,Pdf,Slides,Sheet,Image,McpApp}Viewer.tsx`.
- **Tests:** open, resize, close, version switch, edit and save (409 handling), keyboard toggle; iframe sandbox attributes asserted.
- **Done when:** every artifact type displays in the e2e suite.

### P10.6 Settings, model picker, connectors, skills, usage

- **Goal:** 16 sections 10 and 11.
- **Depends on:** P10.2.
- **Tests:** settings persist; model picker filters; connector OAuth flow with mock server; skills browser search.
- **Done when:** all settings pages exist and pass e2e.

### P10.7 Quality passes

- **Goal:** accessibility, responsiveness, performance.
- **Depends on:** P10.1 to P10.6.
- **Inner steps:** axe-core on all screens; Lighthouse performance >= 90 on the chat page (desktop); bundle budget 250 KB gzip for the initial chat route (code-split viewers, pdf.js and CodeMirror loaded on demand); mobile screenshots at 390 px width.
- **Done when:** budgets met and no critical a11y issues.

---

## Phase P11. Learning loop

### P11.1 Clusters, statistics, correlations

- **Goal:** router knowledge per cluster (05 sections 5 and 7).
- **Depends on:** P6.11.
- **Files:** `router/clusters.py`, `router/stats.py`, `router/correlations.py`, `workers/cron.py` jobs `recluster` (monthly), `stats_update` (hourly).
- **Functions:** `async def update_arm_stats(window) -> None` (weighted labels: benchmark 1.0, exec 0.8, feedback 0.5, judge 0.3), `def rho(errors_a, errors_b) -> float` (04 M4).
- **Tests:** the 04 M4 example (rho = 0.43); weighted counts.
- **Done when:** `arm_stats` and `arm_correlations` filled from the replay store.

### P11.2 Bandit router and team selection

- **Goal:** live arm selection (05 section 6, 04 M9 and M12).
- **Depends on:** P11.1.
- **Files:** `router/bandit.py`, `router/coverage.py`, `router/pool.py`.
- **Functions:** `select_single(cluster, V, budget) -> Arm`, `select_team(cluster, arms, V, k_max, delta) -> list[Arm]` (03 section 4.3 code), `explore_allowed(user, run) -> bool`.
- **Tests:** the 04 M9 example returns team A, B, C; exploration share capped at 5%.
- **Done when:** gate G3 evaluation shows improvement over fixed tables on held-out clusters (or the fixed tables stay).

### P11.3 Calibration and gain model

- **Goal:** trustworthy probabilities and VOC gains.
- **Depends on:** P11.1.
- **Files:** `engine/verifiers/calibration.py`, `engine/calibrate_prob.py`, `engine/voc_fit.py`.
- **Functions:** `fit_verifier_rates(labels) -> dict[(verifier, domain), Rates]` (labeled counts; Dawid-Skene EM when unlabeled), `fit_isotonic(posteriors, labels) -> Calibrator`, `fit_gain_table(decisions) -> dict[key, mean_gain]`.
- **Tests:** synthetic data with known rates recovered within 0.03; calibration error (ECE) after isotonic < 0.05 on dev.
- **Done when:** tau thresholds apply to calibrated probabilities.

### P11.4 Reasoning curves

- **Goal:** fit A and tau_q per (arm, cluster) for 04 M10.
- **Depends on:** P11.1.
- **Functions:** `fit_reasoning_curve(points: list[(tokens, correct)]) -> tuple[float, float]` (nonlinear least squares with bounds).
- **Tests:** recovers parameters from synthetic data.
- **Done when:** `budget_for` uses fitted values when n >= 30.

---

## Phase P12. Evaluation harness and paper artifacts

### P12.1 Datasets and scorers

- **Goal:** the benchmark basket of 19 section 2 with frozen manifests.
- **Files:** `evals/datasets/*.py`, `evals/datasets/manifest.yaml`, `evals/scorers/*.py`.
- **Tests:** scorer unit tests with known answers; manifest hash check.
- **Done when:** all datasets load with dev/test splits and canaries.

### P12.2 Baselines

- **Goal:** every system of 19 section 3.
- **Files:** `evals/baselines/{single,self_consistency,moa,self_moa,debate,routers,fusion,v3_thinker}.py`.
- **Tests:** each baseline runs on 5 items with fakes.
- **Done when:** baselines run live on a 30-item smoke subset within a $5 cap.

### P12.3 Runner and reports

- **Goal:** resumable evaluation runs and paper-ready reports.
- **Files:** `evals/harness.py`, `evals/stats.py`, `evals/report.py`, `api/v1/evals.py`.
- **Functions:** `async def run_eval(suite, system, config, seeds, max_usd) -> EvalRun`, `def report(eval_runs) -> Report` (accuracy with bootstrap CI, McNemar vs best single, cost per solved task, Pareto plot PNG and SVG, LaTeX tables).
- **Tests:** 04 M13 McNemar example (chi2 = 4.36); bootstrap reproducible with a seed.
- **Done when:** one command produces all paper figures from stored runs.

### P12.4 Release package

- **Goal:** reproducibility.
- **Output:** public repository subset (engine, evals, skills, prompts), replay store (outputs and costs, no user data), configs with model versions, a `REPRODUCE.md`.
- **Done when:** a fresh machine reproduces the main table from the replay store without API calls.

---

## Phase P13. Security hardening and launch

### P13.1 Security tests

- **Goal:** prove 17-security.md.
- **Inner steps:** authorization tests for every endpoint (second user gets 404); prompt-injection red-team set (100 documents and pages with hidden instructions; success rate of attacks that cause an external write must be 0%); sandbox egress tests; CSP and iframe tests; secret redaction tests on logs.
- **Done when:** all pass; findings fixed.

### P13.2 Load and resilience

- **Goal:** stable under load.
- **Inner steps:** k6 scenarios: 200 concurrent T1 users, 30 concurrent T3, 10 concurrent T5 with fake LLM latency; chaos: Redis restart, worker kill, provider 429 storms.
- **Done when:** p95 targets in 18 section 2 hold; no lost runs.

### P13.3 Deploy and launch checklist

- **Goal:** production.
- **Checklist:** secrets in the platform secret manager; OpenRouter key rotated; database backups (daily, 14 days) and restore drill; monitoring dashboards and alerts live; budgets configured; privacy policy and terms updated for multi-provider processing; status page; on-call runbook (`docs/runbook.md`) for provider outages (switch pool via flags), cost spikes, and stuck queues.
- **Done when:** checklist signed off.

---

## Appendix A. Definition of done for every pull request

1. Tests added and passing; coverage of new code >= 85% lines.
2. Types pass; lint passes.
3. Contracts unchanged or updated together (OpenAPI, events schema, SQL migration).
4. No prompt text in code; prompt changes bump prompt versions (cache keys change automatically).
5. Costs: any new model call path goes through the ledger and emits `cost.call`.
6. Docs: if behavior differs from these specs, update the spec in the same pull request.

## Appendix B. Suggested build order for a single coding agent

P0 -> P1 -> P2 -> P3 -> P4.1 to P4.3 -> P5.1 to P5.3 -> P6 (all) -> gate G1 -> P8.1 to P8.4 -> P9.1 to P9.2 -> P10.1 to P10.5 -> P7 -> gate G2 -> P4.4, P4.5, P5.4, P8.5, P9.3, P10.6, P10.7 -> P11 -> gate G3 -> P12 -> P13.
