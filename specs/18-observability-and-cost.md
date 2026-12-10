# 18. Observability and cost control

## 1. What we record

| Signal | Tool | Content |
|---|---|---|
| Traces | OpenTelemetry (OTLP) to Tempo, Honeycomb or similar | One trace per run; spans for triage, each LLM call, tool call, verifier, readout, planner cycle, DB and Redis calls |
| LLM traces (optional) | Langfuse self-hosted | Prompts and outputs for admins and evals only (never in private mode) |
| Metrics | OpenTelemetry metrics to Prometheus | Counters and histograms below |
| Errors | Sentry (backend and frontend) | Exceptions with redacted context |
| Logs | JSON lines to stdout | `ts, level, msg, run_id, user_hash, span_id`; never prompts or secrets |
| Business data | Postgres tables (`llm_calls`, `tool_calls`, `engine_decisions`, `usage_ledger`) | Source of truth for cost and learning |

Span attributes for LLM calls follow the OpenTelemetry GenAI conventions: `gen_ai.system=openrouter`, `gen_ai.request.model`, `gen_ai.response.model`, `gen_ai.usage.input_tokens`, `gen_ai.usage.output_tokens`, plus ours: `hive.role`, `hive.strategy`, `hive.tier`, `hive.cached_tokens`, `hive.reasoning_tokens`, `hive.cost_usd`.

## 2. Key metrics and alerts

| Metric | Type | Alert |
|---|---|---|
| `run_duration_seconds{tier}` | histogram | p95 T1 > 6 s for 15 min |
| `ttft_seconds{tier}` | histogram | p50 T1 > 1.5 s for 15 min |
| `run_cost_usd{tier}` | histogram | p95 above tier cap |
| `llm_errors_total{model,code}` | counter | error rate > 5% for a model for 10 min (auto-disable model in router) |
| `cache_hit_ratio{model}` | gauge | below 40% on T3+ for 1 h |
| `empty_answer_total{model,effort}` | counter | > 1% of calls |
| `orchestration_cost_share` | gauge | > 20% |
| `readout_none_wins_total` | counter | informational |
| `bus_notes_delivered_total`, `bus_note_used_total` | counters | informational |
| `queue_depth{queue}` | gauge | runs queue > 50 for 5 min |
| `budget_exhausted_total` | counter | spikes |
| `spend_usd_per_hour` | gauge | > 2x 7-day average |

## 3. Dashboards

1. **Live:** runs per minute by tier, p50/p95 latency, errors by model, queue depth.
2. **Cost:** spend by role, by model, by tier; cache hit ratio; reasoning token share; cost per solved task from the latest eval.
3. **Quality:** readout decisions (confident, budget, no value), cross-exam triggers, verifier pass rates, user feedback rate, regeneration rate.
4. **Router:** traffic by arm, exploration share, posterior changes.

## 4. Cost reconciliation job (every 5 minutes)

1. Find `llm_calls` with `cost_source = 'estimated'` and a `generation_id`.
2. Query OpenRouter `GET /api/v1/generation?id=...` for the exact cost.
3. Update the call, the run total, the usage ledger and the budget; emit `cost.update` if the run is still open.
4. Daily: compare our total with the OpenRouter account usage; alert if the difference is over 1%.

## 5. Kill switches

Feature flags in Redis (`ff:*`), changeable without deploy: disable a model, disable a tool, force max tier (for example cap at T2 during an incident), disable the Thought Bus, disable semantic cache, read-only mode.
