# 06. Token economy and caching

Goal: pay for thinking that changes the answer, and nothing else. This file defines the prompt layout, the reasoning budget rules, the caches, and the cost ledger.

## 1. Targets

| Metric | Target | Measured in |
|---|---|---|
| Cache hit share of input tokens (agentic runs, T3+) | 60% or more | `llm_calls.cached_tokens / input_tokens` |
| Orchestration overhead (triage, judges, planner) | under 15% of run cost | ledger by role |
| Empty-answer calls (reasoning ate the budget) | under 0.5% of calls | `finish_reason = length` and empty content |
| Output tokens per solved task vs. naive self-consistency | 40% less | eval reports |
| T1 time to first token p50 | under 1.5 s | traces |

## 2. Cache-aligned prompt layout (`context/layout.py`)

Providers cache the *start* of a prompt. Anything that changes early breaks the cache for everything after it. So we order content from "never changes" to "changes every call".

| Layer | Content | Changes when | Cache breakpoint |
|---|---|---|---|
| L0 | Core system prompt (`prompts/hive/core_system.md`), versioned, no dates, no user data | Deploy | |
| L1 | Tool schemas, sorted by name, JSON with sorted keys | Tool set version changes (rare) | **BP1** after L1 |
| L2 | Static skills header (how skills work, categories list) | Deploy | |
| L3 | Session context: project instructions, user memory snapshot, attached documents (CAG), chat summaries | Once per chat or when files change | |
| L4 | Conversation history, append-only | Every turn (appends only) | **BP2** after L4 |
| L5 | Dynamic run context: role card, strategy, skill shortlist, peer notes, coarse date ("2026-12-10"), budget hints | Every call | |
| L6 | The current user message or task card | Every call | |

Rules:

1. **Role last.** Different roles (proposer, judge) of the same model share L0 to L4 and differ only from L5. (Fixes W1 in 01.)
2. **No timestamps in L0 to L4.** The date goes in L5, day precision only.
3. **Deterministic serialization:** `json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)` everywhere in prompts.
4. **Append-only history:** never edit earlier turns. Compaction replaces a *block* of old turns with a summary at a stable boundary (section 7), which happens rarely.
5. **Tools are never removed mid-run.** If a tool must be disabled, it stays in the schema and calls are refused by the permission layer (Manus "mask, do not remove").
6. **Explicit breakpoints** (`cache_control`) for providers that need them (Anthropic, Qwen via Alibaba, Gemini explicit): at BP1 and BP2. Automatic caching providers (OpenAI, DeepSeek, Moonshot, Z.AI, Grok, Gemini implicit) need no markers.
7. **Sticky provider:** send `session_id = "{run_id}:{model}"` so OpenRouter keeps the same provider (its cache lives there).

## 3. Provider cache behavior (from OpenRouter docs, November 2026)

| Provider | How | Write cost | Read cost | TTL |
|---|---|---|---|---|
| OpenAI (pre GPT-5.6) | automatic, min 1,024 tokens | free | 0.25x to 0.50x | provider default |
| OpenAI (GPT-5.6+) | automatic or explicit breakpoints | 1.25x (30 min), 2.5x (12 h explicit) | model read rate | 30 min or 12 h |
| Anthropic | automatic (top-level) or up to 4 block breakpoints; min 512 tokens on 5.x models | 1.25x (5 min), 2x (1 h) | 0.1x | 5 min or 1 h |
| DeepSeek | automatic | 1x | 0.1x | provider default |
| Moonshot (Kimi) | automatic | free | 0.25x | provider default |
| Z.AI (GLM) | automatic | free (limited time) | about 0.2x | provider default |
| Alibaba Qwen | breakpoints required | 1.25x | 0.1x | 5 min |
| Google Gemini 2.5+ | implicit automatic; explicit uses last breakpoint only | free (implicit) | 0.25x | about 3 to 5 min |
| xAI Grok | automatic | free | 0.25x | provider default |

The registry stores these per model (`price_cache_read`, `price_cache_write`, `cache_mode`), refreshed from the catalog.

## 4. Reasoning budget rules (`llm/reasoning.py`)

1. Compute `b*` with 04 M10 from the fitted curve for (model, cluster). If no fit exists, use the tier default: T1 0, T2 2,000, T3 6,000, T4 16,000, T5 workers 4,000 per turn.
2. Request form, by model capability:
   - supports `reasoning.max_tokens`: send `{"reasoning": {"max_tokens": b*}}`.
   - effort-only models: pick the effort whose share of `max_tokens` (max/xhigh 95%, high 80%, medium 50%, low 20%, minimal 10%) is closest to `b*`.
   - mandatory reasoning models: never send `none`; use `minimal`.
3. **Answer reserve:** `max_tokens = b* + answer_reserve`, where `answer_reserve` = 400 (short answers), 1,500 (long text), 4,000 (code files), 8,000 (documents). Anthropic rule: `max_tokens` must be strictly greater than the reasoning budget.
4. **Empty-answer guard:** if a stream ends with `finish_reason = "length"` and no visible content, do not retry blindly. Retry once with `b*` halved and the same reserve; record the model quirk; never repeat for that (model, effort) in this process for 24 h.
5. **Hide raw reasoning by default:** request `exclude: true` when we do not need reasoning text (judges, utility). For agents across tool calls, pass `reasoning_details` back unchanged (required by OpenRouter to preserve reasoning across tool calls).
6. **Show summaries, not chains:** the UI shows provider reasoning summaries when available, otherwise our one-line status. Never invent reasoning text.

## 5. Writing less (compact styles)

| Situation | Style instruction | Expected effect |
|---|---|---|
| Non-reasoning model, easy or medium step | Chain of Draft: "Think in short drafts, at most 8 words per step, then give the answer" | Large token cut with similar accuracy on simple reasoning (published: as little as 7.6% of CoT tokens on some tasks) |
| Worker returning to planner | `TaskResult.summary` at most 250 tokens; details go into workspace files | Planner context stays small |
| Proposals for short answers | "FINAL:" line contract; no restating the question | |
| Judges | JSON only, max 150 output tokens, no reasoning | |
| Long final answers | Length target from triage ("about 300 words") | |

Do **not** apply compact styles to hard math or proofs at T3/T4: full reasoning matters there. The router learns per cluster whether the compact style hurts accuracy (strategy arms).

## 6. Caches (Redis 8, keys and TTLs)

| Cache | Key | Value | TTL | Used when |
|---|---|---|---|---|
| Exact answer | `cache:exact:{sha256(model_family|mode|normalized_text)}` | final answer + metadata | 7 days | T1/T2, not personal, not time-sensitive |
| Semantic answer | RedisVL index `idx:semcache`, vector of normalized query | answer, entities, created_at | 7 days | same as exact; similarity >= 0.95 and same named entities and numbers (04 M14) |
| Triage | `cache:triage:{sha256(text)}` | TriageResult | 7 days | messages without attachments |
| Embeddings | `cache:emb:{model}:{sha256(text)}` | float16 vector | 30 days | everywhere |
| Tool: web search | `cache:tool:web_search:{sha256(query|params)}` | results | 1 hour | |
| Tool: web fetch | `cache:tool:web_fetch:{sha256(url)}` | cleaned text | 24 hours (respect cache headers) | |
| Tool: code run | `cache:tool:code:{sha256(code|inputs|image)}` | stdout, files | 7 days | deterministic code only |
| Parsed file pages | Postgres `file_pages` (+ Redis hot copy `cache:page:{file_sha}:{n}`) | text, tables | permanent / 1 day hot | |
| Model catalog | `cache:models:v{n}` | catalog JSON | 6 hours | |
| Prompt prefix registry | `cache:prefix:{model}:{sha256(L0..L4)}` | last used time | 1 hour | tells the scheduler which prefixes are warm |

Never cache: answers that used memory or user files, time-sensitive answers, answers with tools that have side effects, anything from private mode.

Invalidation: keys contain version numbers of prompts and tools (`pv`, `tv`), so a deploy that changes prompts invalidates automatically.

## 7. Context size control (`context/compaction.py`)

Ported from v3 with two changes:

1. **Observation offloading (from Manus):** tool outputs over 2,000 tokens are saved as workspace files; the context keeps a 200-token preview and the path. The agent can read slices with `file_read(path, start, end)`.
2. **Block compaction at stable boundaries:** when history passes 70% of the smallest team member's context, the oldest block of turns (a multiple of 10 turns) is summarized with the v3 checked summary (keeps numbers, names, dates). The boundary is aligned so L0 to L3 stay unchanged and only one cache write happens.

## 8. Cost ledger (`ledger/`)

Fixes the audit defects L1 to L6.

1. **Reserve before dispatch:** `reserve(run_id, est_max_cost)` where `est_max_cost` uses the full request: input tokens, tool schemas, `max_tokens` including reasoning, and cache write prices. Reservation is atomic in Redis (`INCRBYFLOAT` on `budget:run:{id}:reserved` with a Lua check against the cap).
2. **Settle after the call:** replace the reservation with the actual cost from provider usage. If usage is missing, query `GET /api/v1/generation?id=...` within 60 s; if still missing, record the reservation as "estimated" and mark it.
3. **Streams that end without a finish reason** are failures, not free successes.
4. **Housekeeping** (memory writes, titles, compaction) is charged to the same question and shown.
5. **Budgets:** per run (user cap), per chat (optional), per user per month (plan), per organization. Alerts at 70% and 90%.
6. **Display:** every call emits `cost.call` with model, role, tokens (input, cached, output, reasoning) and dollars; the answer shows the sum.

## 9. Batch and offline work

Evaluation and calibration jobs use OpenRouter batch endpoints or cheaper flex tiers when available, never for interactive runs. Their spend goes to a separate `evals` budget.
