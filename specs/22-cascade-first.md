# 22. Cascade-first HIVE (v4.1): changes after the AIME 2026 run

Status: proposed on 2026-12-10, after `eval-results/aime2026-final.jsonl`.
Where this file disagrees with 03, 05, 06 or `config/hive.yaml`, this file wins.
Reproduce every number below with `python scripts/replay_ladder.py eval-results/aime2026-final.jsonl`.

## 1. What the run showed

| # | Finding | Evidence |
|---|---|---|
| F1 | The team knew every answer. DeepSeek V4.1 Flash alone solved all 3 HIVE misses (items 22, 23, 27). HIVE solved all 6 DeepSeek misses. | DeepSeek or HIVE: 30/30 |
| F2 | Answers were accepted with no evidence. | 16 of 30 problems ran no check; all 3 misses are among them |
| F3 | Cause of F2. `none_prior_log_odds: 0.0` makes one answer's P equal its model's prior accuracy. Exec passes stored in `arm_stats` (kept across runs v1, v2, v3) raised Kimi K3.1 Pro's prior to 0.87 to 0.92, above T2 `tau: 0.80`. From then on one Kimi answer stopped the run. | 14 "confident" stops with zero checks, 12 of 14 correct (85.7%) |
| F4 | The expensive model was the default solver. | Kimi answered alone on 18 problems at $0.0235 each; DeepSeek answered alone on 6 at $0.0028 each (6 of 6 right); GPT-6.1 Sol averages $0.0127. Calls that involved Kimi were 95% of HIVE's spend |
| F5 | Thinking budgets were too small for competition math. HIVE caps reasoning at 2,000 tokens (T2) and 6,000 (T3); the single baselines got 8,000 or more. DeepSeek's correct answers used up to 7,375 tokens. | 4 of the 8 T3 problems had a member that returned no answer |
| F6 | No switch after a failure, and the cost cap leaked. | Item 23: 11 calls, $0.1049 (17.9% of the run), no answer; T2 `max_cost_usd` is $0.03 |
| F7 | Most cheap-model failures are visible for free. | 5 of DeepSeek's 6 misses were `finish: length` with no answer; 1 was a wrong answer (item 14) |
| F8 | The exec check is precise but often abstains. | 9 passes, 9 correct; 5 abstains; 0 fails |
| F9 | A ladder beats the crowd on these recorded answers (in-sample). | DeepSeek first, HIVE team only when DeepSeek gives no answer: 29/30 at $0.0064. Same with GPT-6.1 Sol as the second step: 29/30 at $0.0075. HIVE as run: 27/30 at $0.0195 |

Part of F3 to F5 comes from the v4 spec itself (Kimi rated `tier_quality: 5` and used as the default strong model, T2 `tau: 0.80`, the T2 and T3 thinking budgets). This file replaces those choices.

## 2. The new default: a ladder, not a crowd

Idea in one line: one cheap model answers, evidence decides, and the system pays for more only when evidence is missing. The ensemble (T3, T4) becomes the last step, not the first.

Real-life picture: a clinic. A nurse sees every patient, a test confirms the simple cases, and only the unclear cases go to the specialist or to a team meeting.

### 2.1 Rungs (short answers: number, expression, choice, short text)

| Rung | Who | Runs when | Cost seen on AIME |
|---|---|---|---|
| R1 Solve | first model in `solver_order` for the cluster (math now: `deepseek/deepseek-v4.1-flash-1017`) | always | $0.0023 per problem |
| R2 Check | `exec_math` by the coder role; `format` and unit checks for other types | R1 gave an answer and a check exists for the type | about $0.001 (from HIVE item logs) |
| R3 Second opinion | next cheap model of a different family in `solver_order` (`xiaomi/mimo-v2.6-pro`, `z-ai/glm-5.3`) | R2 abstained, or no check exists | measure in P11 |
| R4 Specialist | `specialist.max` (`openai/gpt-6.1-sol` for math today) or `specialist.open` (`moonshotai/kimi-k3.1-pro`) | R1 empty, R2 fail, R1 and R3 disagree, or no evidence yet | GPT-6.1 Sol: $0.0127 average, $0.0314 on the 5 hardest AIME items |
| R5 Team | today's T3 or T4 loop (fusion, cross-exam, referee) | think and deep modes only, when R4 still lacks evidence | tier caps |

### 2.2 Accept rule (replaces the T2 stop)

An answer is accepted only with one of these:

- E1 check pass: an exec check passed on it.
- E2 cross-family agreement: two answers from models of different families are equal after canonicalization.
- E3 trusted single: one answer from a model whose accuracy on this cluster has a lower 90% bound of at least 0.95, counting only `benchmark` and `user` labels (never `exec` or `judge` weak labels). Today only frontier specialists can reach this.

No rule met at the top allowed rung: return the best answer marked `verified: false` with its P. Never silent, never "confident".

### 2.3 Escalate triggers

| Trigger | Meaning |
|---|---|
| `empty` | no parsable answer, `finish: length`, or a content filter stop |
| `check_fail` | E1 check failed |
| `disagree` | two answers differ |
| `no_evidence` | an answer exists but E1 to E3 are not met |

### 2.4 Modes

| Mode | Rungs | V (value of a right answer) |
|---|---|---|
| fast | R1, R2, R4 (R4 only on `empty` or `check_fail`) | $0.01 |
| auto (default) | R1 to R4 | $0.05 + $0.20 x difficulty |
| think | R1 to R5 | $0.20 |
| deep | R1 to R5, R5 = T4 | $1.00 |
| open only (private) | same rungs, R4 = `specialist.open`, R5 = open team | same |

## 3. Step-by-step design

### 3.1 `engine/ladder.py` (new)

- Input: `HiveRun`, `RunState` after triage (answer type, cluster, difficulty, mode, open_only).
- Output: `Outcome` with `answer`, `p`, `evidence: list[str]` (for example `["exec_pass"]`, `["agree:deepseek+xiaomi"]`), `verified: bool`, `rungs_used`, `stop_reason`.
- Inner steps:
    1. R1: `proposer.propose(run, state, arm)` with `max_output_tokens = r1_max_output_tokens` (section 4).
    2. On `empty`: mark the model as failed for this run, go to R4 (fast, auto) or R3 (think, deep).
    3. R2: `checks.exec_math(run, state)` when the type allows it. Pass: accept (E1). Fail: go to R4. Abstain: go to R3.
    4. R3: one proposal from the next model of a different family. Equal answers: accept (E2). Different: go to R4.
    5. R4: one specialist proposal. Equal to any earlier answer: accept (E2). E3 holds for the specialist: accept. Else R5 when the mode allows it, otherwise return `verified: false`.
    6. R5: hand the state (all candidates and checks so far) to the existing T3 or T4 loop in `controller._loop`.
- Functions: `solve_short(run, state) -> Outcome`, `next_rung(state, trigger) -> Rung`, `accept(state, key) -> list[str]` (evidence list, empty means no), `replay_policy(rows, policy) -> ReplayResult` (pure function used by tests and by `scripts/replay_ladder.py`).
- Optimization: R1 and R2 share one prompt prefix (cache); R2 and R3 may start together when the triage verifiability is `none`; every rung reserves its expected cost before launch (3.4).

### 3.2 `engine/controller.py`

- `solve()`: short answer types in fast, auto, think and deep go to `ladder.solve_short` first. Long text and artifacts keep the 03 flow. Code with tests uses the same ladder with the test run as the E1 check.
- Remove the `empty_answer_retry_factor` path for short answers: an empty answer never retries the same model with less budget.
- `_team(..., exclude=...)` excludes by model, not by `model|strategy`, after an empty answer.

### 3.3 `engine/stopping.py` and `engine/readout.py`

- `confident(state)` returns `False` when `ladder.accept(state, lead)` is empty, whatever P says.
- Keep `none_prior_log_odds: 0.0` for display if you like; the stop decision no longer depends on it.
- Add `readout.evidence(state, key) -> list[str]` and send it in `answer.completed` so the UI can show a "Checked" or "Not checked" label.

### 3.4 Costs and retries

- A model that returned `empty` is not called again in the same run.
- `run.reserve(expected_usd)` before each launch; refuse the launch when the reservation would pass the question cap; cancel in-flight calls when the cap is reached. This closes the item 23 leak.

### 3.5 `router/pool.py` and router stats

- `prior_accuracy(model, cluster, difficulty, for_accept=False)`: unchanged for routing. With `for_accept=True` it uses only `benchmark` and `user` labels and returns the lower 90% bound of the Beta posterior.
- New `solver_order(cluster, open_only)`: models with accuracy of at least 0.75 on the cluster, sorted by accuracy per dollar. Cold start: the order in `roles.yaml`.

### 3.6 `llm/reasoning.py`

- R1 budget: per model and cluster, the 95th percentile of output tokens on correct dev answers times 1.2 (AIME: 7,375 x 1.2 = 8,850, round to 9,000). Do not take `min(default, M10)` for R1.
- T3 and T4 member budgets: at least the R1 budget of that model.

### 3.7 Evaluation harness (`evals/harness.py`, `evals/systems.py`)

- New systems: `ladder-open`, `ladder-max`, `cascade:<cheap>><specialist>` (the replay rule run live), `sc3:<model>` (3 samples, majority vote).
- `--freeze-learning` on by default for suites: copy `arm_stats` at start, never write it during the run. Report the snapshot hash.

## 4. Config

`config/hive.yaml`, new block:

```yaml
ladder:
  enabled_for: [fast, auto, think, deep]
  answer_types: [number, expression, choice, short_text]
  r1_max_output_tokens: 9000        # p95 of correct dev answers x 1.2; refit per model and cluster in P11
  accept:
    trusted_single_min_bound: 0.95  # E3: lower 90% bound, benchmark and user labels only
    cross_family: true              # E2
  escalate_on: [empty, check_fail, disagree, no_evidence]
  same_model_retries: 0
  audit_check_share: 0.2            # extra checks on E3 answers, after the reply, to keep calibration honest
```

`config/roles.yaml`, new keys:

```yaml
solver_order:                        # cold start; router stats replace it per cluster
  default: [deepseek/deepseek-v4.1-flash-1017, xiaomi/mimo-v2.6-pro, z-ai/glm-5.3]
  math: [deepseek/deepseek-v4.1-flash-1017, xiaomi/mimo-v2.6-pro, z-ai/glm-5.3]
specialist:
  max: [openai/gpt-6.1-sol, anthropic/claude-sonnet-5.5]
  open: [moonshotai/kimi-k3.1-pro, deepseek/deepseek-v4-pro-0813]
```

Also: `moonshotai/kimi-k3.1-pro` leaves the first wave of `proposer` for short math answers.

## 5. Tests (all pass before any new live run)

| Test | Checks |
|---|---|
| `test_single_unchecked_cheap_answer_does_not_stop` | one answer, prior 0.92 from exec labels, no check: `confident()` is False |
| `test_learned_trust_cannot_skip_check` | a model with 50 exec passes still gets R2 when a check exists |
| `test_empty_answer_switches_model` | R1 returns `finish: length`; the next call uses another model; the first is never called again |
| `test_cost_cap_counts_in_flight` | two launches whose reservations pass the cap: the second is refused |
| `test_ladder_replay_aime` | `replay_policy` on `aime2026-final.jsonl` gives 29/30 and at most $0.0080 per item for "cheap first, GPT-6.1 Sol when empty" |
| `test_eval_freezes_learning` | a suite run leaves `arm_stats` unchanged |

## 6. Evaluation plan (in this order)

1. Build sections 3 to 5 using AIME 2026 only (it is now development data). Tag the commit `v4.1-frozen`.
2. HMMT February 2026 (33 problems), one run, frozen engine, no fixes after seeing results. Systems: DeepSeek alone, `sc3:deepseek`, `cascade:deepseek>gpt-6.1-sol`, `ladder-open`, `ladder-max`, GPT-6.1 Sol, Claude Sonnet 5.5, and `hive-open` (old crowd, as an ablation).
3. Cost claim: a mixed set of 300 questions (60% easy, 30% medium, 10% hard) from the 19 basket. Compare `ladder-max` with GPT-6.1 Sol alone: cost at equal accuracy.
4. Accuracy claim: a set where top models still fail often (HLE text-only subset or a SWE-bench Pro subset, from 19). `ladder-max` with R5 against the best single frontier model.
5. Always report: accuracy, $ per item, share escalated per rung, and accuracy of answers marked `verified: true`.

Gates (targets, write them down before step 2):

| Gate | Passes if |
|---|---|
| L1 | `ladder-max` on HMMT solves at least GPT-6.1 Sol's count minus 1, at no more than 60% of its cost |
| L2 | `ladder-open` on HMMT solves at least DeepSeek alone plus 3, at no more than 3 times its cost |
| L3 | answers marked `verified: true` are at least 98% correct |
| L4 | on the mixed set, `ladder-max` is within 1 point of GPT-6.1 Sol at no more than 50% of its cost |

If L1 fails, the router should simply send that cluster to the specialist first. The product still wins on mixed traffic (L4), which is where the money is.

## 7. What does not change

Thought Bus, skills, files, artifacts, memory and the UI plan. The crowd (T3, T4) stays for think and deep modes and for tasks with no check.
