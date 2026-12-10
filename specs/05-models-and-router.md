# 05. Model registry and router

How the system knows every model (price, context, features), which models it uses for which job, and how it learns which model is good at what.

## 1. Model registry (`llm/registry.py`, `llm/catalog_sync.py`)

Source of truth: OpenRouter `GET /api/v1/models`, synced every 6 hours by the scheduler, plus a hand-written overlay file `config/models.overlay.yaml`.

Stored per model (table `models`, see contracts/13-data-model.sql):

| Field | From | Notes |
|---|---|---|
| `id` (slug), `name`, `vendor`, `family` | API + overlay | family groups vendors for judge independence (anthropic, openai, google, deepseek, moonshot, zhipu, qwen, minimax, xiaomi, meta, mistral, amazon, tencent, nvidia, xai) |
| `context_length`, `max_output` | API | |
| `price_in`, `price_out`, `price_cache_read`, `price_cache_write`, `price_request` | API | never treat unknown as zero |
| `supported_parameters` | API | tools, response_format, structured_outputs, reasoning, logprobs, top_logprobs, seed |
| `reasoning` flags | API | `supported_efforts`, `default_effort`, `supports_max_tokens`, `mandatory` |
| `modalities` | API | text, image, file, audio, video in and out |
| `open_weights` | overlay | true for Kimi, DeepSeek, GLM, Qwen open, MiniMax, MiMo, Ergo, Nemotron, Mistral Large 4, Muse Spark Open |
| `tier_quality` | overlay then learned | 1 to 5 |
| `roles_allowed` | overlay | which roles may use it |
| `quirks` | overlay | e.g. "returns empty content when reasoning hits max_tokens" |
| `status` | sync | active, deprecated, unavailable (with reason) |

Rules:

1. A model with unknown price can be shown but never selected for paid runs (keeps the v3 rule).
2. Deprecated slugs map to replacements in the overlay; runs record the concrete model returned by OpenRouter (`response.model`).
3. Price changes are versioned (`model_prices` history) so old runs keep their true cost.

## 2. Initial pool (snapshot, December 2026; verify live before use)

Prices are $/M tokens (input / output). Sources: OpenRouter model pages and public comparisons from October to December 2026. They change often; the sync job is the source of truth.

**Open-weight workers (main HIVE-Open pool)**

| Slug | In / out | Notes and suggested roles |
|---|---|---|
| `deepseek/deepseek-v4.1-flash-1017` | 0.15 / 0.60 | Very cheap, strong math and code; proposer, coder, judge for non-DeepSeek authors |
| `z-ai/glm-5.3` | 0.079 / 1.40 (headline host) | Strong reasoning; proposer, planner |
| `xiaomi/mimo-v2.6-pro` | 0.435 / 0.87 | Good quality per dollar; proposer, synthesizer |
| `moonshotai/kimi-k3.1-pro` | 2.00 / 10.00, cache read 0.20 | Strongest open model of the snapshot; planner, referee, hard proposer |
| `moonshotai/kimi-k3` | cheap hosts about 0.16 / 9.3 | Proposer for long context and vision |
| `deepseek/deepseek-v4-pro-0813` | about 0.66 / 1.98 | Strong generalist; proposer, planner |
| `amazon/ergo` | 0.765 / 2.385 | Agentic, tool use; worker |
| `qwen/qwen-4-35b-a3b` (verify slug) | very cheap | Triage, summarizer, utility |
| MiniMax M3.1 Flash, Tencent Hy4 and Hy4 flash, Mistral Large 4 | see catalog | Extra diversity candidates for coverage |

**Cheap closed helpers (judges, utility)**

| Slug | In / out | Role |
|---|---|---|
| `anthropic/claude-haiku-5.5` | 0.10 / 0.50 | Cross-family judge, triage fallback |
| `openai/gpt-6-luna` | 0.10 / 0.50 | Cross-family judge |
| `google/gemini-3.8-flash` | about 0.75 / 3.75 | Vision and long video or audio |

**Frontier baselines and optional referee (HIVE-Max only)**

| Slug | In / out |
|---|---|
| `anthropic/claude-opus-5.5` | 4 / 20 |
| `anthropic/claude-sonnet-5.5` | 2 / 10 |
| `openai/gpt-6.1-sol` | 2 / 10 |
| `google/gemini-4-argon` | 4 / 20 (from 2026-12-01) |
| `openai/gpt-6-astra` | 10 / 50 |
| Claude Fable 5.2 | top of leaderboards in December 2026; very expensive; baseline only |

## 3. Roles and default assignments (`config/roles.yaml`)

| Role | Needs | Default primary | Fallbacks |
|---|---|---|---|
| `triage` | JSON, fast, cheap | qwen-4-35b-a3b | claude-haiku-5.5 |
| `proposer` | reasoning | from team selection (section 5) | any eligible arm |
| `coder` | tools, code | deepseek-v4.1-flash | glm-5.3, kimi-k3.1-pro |
| `judge` | JSON, different family from author | claude-haiku-5.5, gpt-6-luna, deepseek-v4.1-flash | rotate by family |
| `synthesizer` | long writing | mimo-v2.6-pro | kimi-k3.1-pro |
| `planner` | long context, planning | kimi-k3.1-pro | deepseek-v4-pro, glm-5.3 |
| `worker` | tools | per task kind (section 5) | |
| `task_judge` | JSON | glm-5.3 | deepseek-v4-pro |
| `summarizer` | cheap | qwen-4-35b-a3b | deepseek-v4.1-flash |
| `vision` | image input | kimi-k3.1-pro | gemini-3.8-flash |
| `referee` | strongest allowed | kimi-k3.1-pro (Open) | claude-opus-5.5 or gpt-6.1-sol (Max) |
| `embedder` | embeddings | openai/text-embedding-3-small | any OpenRouter embedding model |

## 4. Provider routing settings (per request)

OpenRouter lets us control which provider serves a model. Defaults:

| Setting | Value | Why |
|---|---|---|
| `provider.quantizations` | exclude `fp4`, `int4` for proposer, referee, judge | Quantized hosts can lose accuracy on some prompts |
| `provider.sort` | `price` for utility roles, `throughput` for interactive T1 | Cost vs. speed |
| `:exacto` suffix | on for tool-calling roles | Ranks providers by tool-calling quality |
| `session_id` | `{run_id}:{model}` | Sticky routing so cache hits happen (06) |
| `provider.zdr` | true when the user enables "private mode" | Zero data retention endpoints only |
| `models` fallback list | 2 alternates of the same family and tier | Outages |
| `usage.include` | true | Exact token and cost accounting |

## 5. Arms, clusters and statistics (`router/`)

**Arm** = (model, strategy, effort). Example: (`z-ai/glm-5.3`, `pot`, `medium`).

**Clusters:** embed a large training set of questions (benchmark dev splits, synthetic questions from each skill's examples, anonymized opt-in traffic) and run k-means with K = 64. Each new query is assigned to its nearest centroid (`router/clusters.py`). Re-cluster monthly; keep old ids for history.

**Statistics per (arm, cluster)** in table `arm_stats`:

| Field | Meaning |
|---|---|
| `n`, `s` | tries and successes (labeled) |
| `acc_mean`, `acc_var` | Beta posterior (04 M12) |
| `cost_mean`, `cost_p90` | dollars per call |
| `latency_p50`, `latency_p95` | seconds |
| `tokens_out_mean`, `reasoning_mean` | |
| `solved_ids` | bitmap of dev question ids solved (for coverage, 04 M9) |
| `fit_A`, `fit_tau` | reasoning curve fit (04 M10) |

**Error correlation matrix** per cluster between arms (04 M4), in `arm_correlations`.

## 6. Router decisions

1. **T1 and T2 (single model):** pick the arm maximizing `theta - lambda * cost / cost_max` where theta is a Thompson draw (04 M12) and lambda comes from V. Exploration is capped: at most 5% of T1/T2 traffic explores, and never for users who pinned a model.
2. **T3 and T4 (team):** `select_team` from 03 section 4.3 (coverage greedy with the quality guard).
3. **Workers (T5):** by task kind: research -> best tool-calling arm; code -> coder; write -> synthesizer; analyze -> pot-capable arm.
4. **User pinned a model:** respect it for the primary answer; HIVE may still add checks if the mode allows.

## 7. Updating statistics (`router/stats.py`, scheduler job `stats_update`)

Labels come from: benchmark runs (exact labels), executable verifier outcomes (strong proxy labels), user feedback (thumbs, regenerate, edits; weak labels), and judge outcomes (weakest). Each source has a weight: benchmark 1.0, exec verifier 0.8, user feedback 0.5, judge 0.3. Posterior updates use weighted counts.

## 8. How we know the router works

Required baselines (from LLMRouterBench lessons): best single model, random team of same size, Avengers-Pro style cluster routing, OpenRouter Auto router. Metrics: accuracy, cost, Pareto distance, gain over best single at equal cost. Router changes ship only if they do not lose to the best single model on the held-out clusters.
