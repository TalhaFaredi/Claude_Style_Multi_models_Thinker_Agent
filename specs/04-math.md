# 04. The math behind HIVE (explained simply)

Every rule in the engine comes from a small formula. Each formula below has: the idea in plain words, the symbols, and a worked example as **Input -> Step -> Output**. Code locations are given so the coding agent knows where each formula lives.

Money is in US dollars. "Per million" prices are written as `$/M`.

---

## M1. Cost of one model call (with prompt cache)

**Idea:** you pay for the words you send and the words you get back. Words the provider already has in its cache are much cheaper.

```
cost = ( u*Pin + c*Pin*r + w*Pin*m + o*Pout ) / 1,000,000
```

| Symbol | Meaning |
|---|---|
| u | input tokens not in cache |
| c | input tokens read from cache |
| r | cache read multiplier (0.1 means 10% of normal price) |
| w | input tokens written to cache (first time) |
| m | cache write multiplier (1.0 to 1.25 for 5 minutes, depends on provider) |
| o | output tokens, **including hidden reasoning tokens** |
| Pin, Pout | price per million input and output tokens |

**Example** (DeepSeek V4.1 Flash, Pin = 0.15, Pout = 0.60, r = 0.1)

- Input: prompt 20,000 tokens, 18,000 of them cached; output 1,500 tokens.
- Step: uncached 2,000 x 0.15 = 300. Cached 18,000 x 0.15 x 0.1 = 270. Output 1,500 x 0.60 = 900. Sum 1,470.
- Output: 1,470 / 1,000,000 = **$0.00147**. Without cache: (20,000 x 0.15 + 900) / 1,000,000 = $0.0039. Cache saves **62%**.

Code: `llm/pricing.py::call_cost()`. Always use the provider-reported usage after the call (`prompt_tokens_details.cached_tokens`, `cache_write_tokens`) to reconcile.

---

## M2. Saving when a team shares one prompt start (fan-out)

**Idea:** if 5 agents of the same model get the same long start of the prompt, the provider reads it from cache for agents 2 to 5.

```
with_cache    = P*m + (k-1)*P*r + k*s
without_cache = k*(P + s)
```

P = shared prefix tokens, s = private suffix tokens per agent, k = agents.

**Example** (r = 0.1, m = 1.0)

- Input: P = 20,000, s = 500, k = 5.
- Step: with cache = 20,000 + 4 x 2,000 + 5 x 500 = 30,500. Without = 5 x 20,500 = 102,500.
- Output: saving = 1 - 30,500 / 102,500 = **70.2%**. (With Anthropic-style m = 1.25: 35,500 vs 102,500, saving 65.4%.)

Conditions: the prefix must be byte-identical, the calls must reach the same provider (OpenRouter `session_id` sticky routing), and agents 2..k should start after agent 1 has passed prefill (wait for its first streamed token). Code: `context/layout.py`, `engine/proposer.py::launch_wave()`.

---

## M3. Majority vote when voters are independent

**Idea:** if each voter is right more often than wrong, a group vote is right more often than one voter.

For 3 voters each right with probability p: `P = p^3 + 3*p^2*(1-p)`.

**Example**

- Input: p = 0.7.
- Step: 0.343 + 3 x 0.49 x 0.3 = 0.343 + 0.441.
- Output: **0.784**. With 5 voters: 10 x 0.343 x 0.09 + 5 x 0.2401 x 0.3 + 0.16807 = **0.837**.

Warning: this only holds when mistakes are independent. M4 shows what happens when they are not.

---

## M4. Copies of one model are not independent voters

**Idea:** five copies of one model often make the *same* mistake. They count as fewer "real" voters.

```
n_eff = n / (1 + (n-1)*rho)
```

rho = error correlation between two voters (0 = independent, 1 = always wrong together).

**Example**

- Input: n = 5 copies of one model, rho = 0.6.
- Step: 1 + 4 x 0.6 = 3.4. 5 / 3.4.
- Output: **1.47** real voters. Five models from different companies with rho = 0.25: 5 / 2.0 = **2.5** real voters.

How to measure rho between models i and j on a dev set (e = error rate):

```
rho_ij = ( P(both wrong) - e_i*e_j ) / sqrt( e_i*(1-e_i) * e_j*(1-e_j) )
```

- Input: e_i = 0.30, e_j = 0.35, both wrong on 20% of questions.
- Step: numerator 0.20 - 0.105 = 0.095. Denominator sqrt(0.21 x 0.2275) = 0.2186.
- Output: rho = **0.43**.

Guard (from Self-MoA): a different vendor only helps if it is *nearly as strong*. A much weaker model adds noise. Rule: team members must be within delta = 5 accuracy points of the best model on that question type. Code: `router/correlations.py`, `router/coverage.py`.

---

## M5. Coverage versus choosing (headroom)

**Idea:** a team can only be right if *someone* in the team is right (coverage). Then the system must *find* that person (readout).

```
coverage (independent case) = 1 - (1-p1)*(1-p2)*...*(1-pk)
final accuracy = coverage * P(readout picks a correct answer | someone is correct)
headroom H = coverage - accuracy_of_plain_vote
```

**Example**

- Input: three models right with p = 0.40, 0.35, 0.30.
- Step: 1 - 0.6 x 0.65 x 0.7 = 1 - 0.273.
- Output: coverage = **0.727**. If plain vote gets 0.55, headroom H = **0.177**: up to 17.7 points can be won by better checking, never more.

In practice, measure coverage directly on dev data (how many questions at least one member solved). Code: `evals/metrics.py::coverage()`.

---

## M6. Combining weak checkers (verifier fusion)

**Idea:** each checker is imperfect. We know from past data how often it says "pass" when the answer is right (a) and when it is wrong (b). Add up the evidence in "log-odds" units.

```
logit(P) = logit(prior) + kappa * sum over checkers of:
           ln(a/b)            if checker says pass
           ln((1-a)/(1-b))    if checker says fail
P = 1 / (1 + e^(-logit))
```

kappa (0.7) shrinks the total because checkers are not fully independent. Checkers in the same independence group (for example two judges from the same company) count as one, averaged.

**Example**

- Input: prior 0.5 (logit 0). Unit tests: a = 0.95, b = 0.10, said **pass**. Cheap judge: a = 0.80, b = 0.40, said **fail**.
- Step: tests add ln(9.5) = +2.251. Judge adds ln(0.2/0.6) = -1.099. Sum = 1.153. Without shrink: P = 1/(1 + e^-1.153) = 0.760. With kappa = 0.7: logit 0.807, P = 1/(1 + 0.446).
- Output: **P = 0.69**.

Where a and b come from: labeled dev sets per domain (`verifier_calibration` table). Without labels: Dawid-Skene style EM on agreement patterns (weak supervision, as in Weaver). Code: `engine/verifiers/fusion.py`, `engine/verifiers/calibration.py`.

---

## M7. When to stop asking for more answers (adaptive stop)

**Idea:** if the first few answers all agree, more answers rarely change the result. Stop early and save money.

Let a = votes for the leading answer, b = votes for the second answer. Our belief about the leader's share against the second is a Beta(a+1, b+1) curve. Stop when

```
P(leader beats second) = 1 - I_0.5(a+1, b+1)  >=  tau
```

`I_0.5` is the regularized incomplete beta function (`scipy.special.betainc`). For whole numbers there is an easy form: with n' = a + b + 1,
`I_0.5(a+1, b+1) = (sum of C(n', j) for j = a+1 .. n') / 2^n'`.

**Example**

- Input: 3 answers, all equal (a = 3, b = 0), tau = 0.90.
- Step: n' = 4. Sum of C(4, j) for j = 4 is 1. 1 / 16 = 0.0625. 1 - 0.0625.
- Output: **0.9375 >= 0.90: stop.** We saved every further answer.

Quick table:

| Leader a | Second b | P(leader beats second) | Stop at tau 0.90? |
|---|---|---|---|
| 2 | 0 | 0.875 | no |
| 3 | 0 | 0.938 | yes |
| 3 | 1 | 0.813 | no |
| 4 | 1 | 0.891 | no |
| 5 | 1 | 0.938 | yes |
| 5 | 2 | 0.855 | no |
| 6 | 2 | 0.910 | yes |

Weighted version: use weighted votes (model reliability x confidence) as a and b; Beta with decimals is fine. When providers return log-probabilities, low-confidence answers get small weight (DeepConf idea). Important: this rule finds the *most likely* answer; whether that answer is *correct* comes from M6 calibration. Code: `engine/stopping.py`.

---

## M8. One rule for every next step (value of computation)

**Idea:** every extra step (another model, a checker, a debate round, a stronger model) costs money and may raise the chance of being right. Do the step only if the expected gain in value is bigger than its cost.

```
net(a) = dP(a) * V - cost(a)
do argmax net(a) if it is > 0, else stop
```

| Symbol | Meaning |
|---|---|
| V | value of a correct answer in dollars (set by mode and budget) |
| dP(a) | expected increase of P(final answer is correct) after action a |
| cost(a) | expected dollar cost of action a |

**Example** (V = $0.20, current P = 0.80)

| Action | dP | Cost | Net |
|---|---|---|---|
| Run unit tests in sandbox | 0.08 | $0.0005 | 0.016 - 0.0005 = **+0.0155** |
| One more model (GLM-5.3) | 0.03 | $0.004 | 0.006 - 0.004 = +0.002 |
| Ask frontier referee | 0.10 | $0.08 | 0.020 - 0.080 = -0.060 |

- Output: run the tests first. Then compute again. Stop when every net is 0 or less.

Where dP comes from: a gain table learned from logged runs and offline replays, keyed by state (tier, domain, answer type, current P bucket, agreement pattern) and action. This is classic metareasoning (Russell and Wefald, 1991) applied to model teams. Code: `engine/voc.py`.

---

## M9. Choosing the team (coverage greedy)

**Idea:** start with the best value model. Then add the model that solves the most *new* questions (ones the team cannot solve yet), if that is worth its price.

```
add model j if  ( Cov(S + j) - Cov(S) ) * V - cost_j  >  0
```

**Example** (dev set: 200 competition math questions, V = $0.20)

- Input: A solves 120 (60%), B solves 110 (55%), C solves 100 (50%). A or B: 150 (75%). A or C: 140 (70%). A or B or C: 160 (80%). Costs per question: B $0.004, C $0.006, D $0.010.
- Step: start with A. B adds 15 points: 0.15 x 0.20 = $0.030 > $0.004, add B. C then adds 5 points: $0.010 > $0.006, add C. D would add 1 point: $0.002 < $0.010, stop.
- Output: team = **A, B, C**.

Note: coverage counts "someone in the team solves it". The readout (M6, M7) must still find the right member. Code: `router/coverage.py::select_team()`.

---

## M10. How much should a model think (reasoning budget)

**Idea:** more thinking tokens help less and less. Stop buying thinking when the next tokens add less value than they cost.

Model of accuracy versus reasoning tokens b:

```
Acc(b) = A * (1 - e^(-b/tau_q))
best budget  b* = tau_q * ln( V*A / (c*tau_q) )     (b* = 0 if the log is negative)
```

| Symbol | Meaning |
|---|---|
| A | best accuracy the model can reach on this kind of question |
| tau_q | difficulty scale in tokens (hard question: large) |
| c | price of one output token = Pout / 1,000,000 |

**Example A** (cheap model, hard question)

- Input: V = 0.20, A = 0.9, tau_q = 4,000, Pout = 0.60 so c = 0.0000006.
- Step: V x A = 0.18. c x tau_q = 0.0024. 0.18 / 0.0024 = 75. ln 75 = 4.32.
- Output: b* = 4,000 x 4.32 = **17,270 reasoning tokens**.

**Example B** (same model, easy question, tau_q = 500): 0.18 / 0.0003 = 600, ln 600 = 6.40, b* = **3,200 tokens**.

**Example C** (expensive model Pout = $10/M, hard): 0.18 / 0.04 = 4.5, ln 4.5 = 1.50, b* = **6,016 tokens**.

Then set the request: `reasoning.max_tokens = b*` (models that accept budgets) or the effort level whose share of `max_tokens` is closest, and always `max_tokens >= b* + answer_reserve`. A and tau_q are fitted per (model, cluster) from logged runs. Code: `llm/reasoning.py::budget_for()`.

---

## M11. Time of a parallel plan (critical path)

**Idea:** tasks that do not depend on each other run at the same time. Total time is the longest chain, not the sum.

- Input: A (20 s) then C (30 s); B (40 s) then C.
- Step: C waits for the slower of A and B: max(20, 40) + 30.
- Output: **70 s** instead of 90 s in a row (1.29x faster).

Code: `engine/planner/scheduler.py::critical_path()`. The planner prefers plans with a shorter critical path when costs are equal.

---

## M12. Learning which model is good at what (Beta posterior and Thompson sampling)

**Idea:** count wins and losses per model per question type. Use the counts as a belief, and sometimes try a less-proven model to learn (exploration).

```
mean accuracy = (s + 1) / (n + 2)          s = successes, n = tries
exploration: draw theta ~ Beta(s + 1, n - s + 1), use theta instead of the mean
routing score = theta - lambda * cost / cost_max
```

- Input: a model solved 8 of 10.
- Step: (8 + 1) / (10 + 2).
- Output: mean **0.75**; random draws spread roughly 0.5 to 0.9, so it is sometimes tried even if another model's mean is a bit higher.

Code: `router/bandit.py`, `router/stats.py`.

---

## M13. Is the improvement real? (statistics for the paper)

**McNemar test** on the same questions: b = questions A got right and B wrong, c = the opposite.

```
chi2 = (|b - c| - 1)^2 / (b + c)      significant at 5% if chi2 > 3.841
```

- Input: b = 30, c = 15.
- Step: (15 - 1)^2 / 45 = 196 / 45.
- Output: chi2 = **4.36 > 3.84**: significant.

**Paired bootstrap:** resample questions with replacement 10,000 times, compute the accuracy difference each time, report the middle 95% range.

**Cost per solved task** = total dollars / number correct.

- Input: model X 70% at $0.05 per task; HIVE 74% at $0.03 per task.
- Step: 0.05 / 0.70 and 0.03 / 0.74.
- Output: X **$0.071**, HIVE **$0.041** per solved task.

**Pareto dominance:** A dominates B if A is at least as accurate and at least as cheap, and strictly better in one. Code: `evals/stats.py`.

---

## M14. Semantic cache threshold

**Idea:** reuse an old answer for a very similar question. A looser match gives more reuse but more wrong reuse.

```
gain per query = h(s) * C_avg - V * f(s)
```

h(s) = hit rate at similarity threshold s, f(s) = wrong-hit rate, C_avg = average cost of a fresh answer.

- Input: C_avg = $0.01, V = $0.05. At s = 0.95: h = 12%, f = 0.2%. At s = 0.90: h = 20%, f = 2%.
- Step: 0.95: 0.0012 - 0.0001. 0.90: 0.0020 - 0.0010.
- Output: **s = 0.95 wins** ($0.0011 vs $0.0010 per query). Re-measure h and f monthly. Code: `context/semantic_cache.py`.

---

## M15. Whole document in the prompt (CAG) or search pieces (RAG)?

**Idea:** a small document can be put whole into the prompt and cached; follow-up questions then pay only the cheap cache price. A big document is cheaper to search.

```
CAG cost per follow-up  ~ D * r * Pin
RAG cost per follow-up  ~ (K + q) * Pin
break-even size D* = K / r
```

D = document tokens, r = cache read multiplier, K = retrieved tokens per question, q = question tokens.

- Input: r = 0.1, K = 4,000.
- Step: D* = 4,000 / 0.1.
- Output: **D* = 40,000 tokens.** Below 40k tokens CAG is both cheaper and better (the model sees everything). From 40k to 200k: answer the *first* question with CAG (no waiting for indexing, so the first answer comes in seconds), then use RAG for narrow follow-ups and CAG for "whole document" questions. Above 200k: RAG. Code: `files/cag.py::choose_mode()`.

---

## Symbol cheat sheet

| Symbol | Plain meaning |
|---|---|
| p | chance a model is right |
| rho | how often two models are wrong together (0 to 1) |
| V | how many dollars a correct answer is worth to us |
| tau | confidence needed to stop |
| a, b (M6) | checker says "pass" when right (a) and when wrong (b) |
| a, b (M7) | votes for the first and second answers |
| kappa | shrink factor for overlapping evidence |
| r, m | cache read and write price multipliers |
| b* | best number of thinking tokens |
