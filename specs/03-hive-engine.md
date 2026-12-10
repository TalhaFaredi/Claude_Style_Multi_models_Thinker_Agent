# 03. The HIVE engine (core intelligence)

HIVE = **H**eterogeneous **I**nference with **V**alue-guided **E**nsembles.

This is the most important spec. It explains how several models think together, how the system decides how much thinking to buy, and how the final answer is chosen. The math behind every rule is in 04-math.md (section numbers like M7 point there).

## 1. The idea in simple words

1. **Look first (triage).** Decide what kind of question this is, how hard it is, and whether the answer can be checked by a machine.
2. **Spend only what the question deserves (compute ladder).** Easy question: one good cheap model. Hard question: a small team.
3. **Pick a team that covers each other's blind spots (coverage).** Choose models that solve *different* questions, but only strong ones.
4. **Check, do not argue (verification).** Run code, re-compute math, test constraints, ask cheap judges from other model families.
5. **Choose with evidence (readout).** Combine all checks with learned weights. Never "average" answers.
6. **Stop when it is clear (adaptive stop).** Every next step must be worth its money (VOC rule).
7. **Talk only when it can help (targeted cross-examination).** Two strong answers disagree? Show each author the evidence against them, once or twice. No open-ended debate.
8. **Big tasks get a project manager (planner).** Planner, workers with fresh minds, and a judge who decides if the project continues.
9. **Learn from every run.** Update which model is good at what, and which checker can be trusted.

## 2. Evidence behind each principle

| Principle | What the research found | What HIVE does |
|---|---|---|
| P1 Spend where needed | MaAS (ICML 2025) samples query-dependent agent systems and exits early on easy queries; Avengers-Pro routes by a performance-efficiency score and reaches a Pareto frontier | Triage plus compute ladder; value per correct answer V sets the exchange rate |
| P2 Vote first, debate with evidence | "Debate or Vote" (NeurIPS 2025): majority voting explains most debate gains; debate alone is a martingale. "When Debate Helps" (Oct 2026): debate helps only if a correct minority exists and the readout uses verification | Independent proposals, then verification-aware readout; cross-examination only with evidence, max 2 rounds |
| P3 Diversity only among strong models | Self-MoA (TMLR 2026): mixing weaker models often lowers quality; X-MAS: heterogeneous teams help when models are chosen per function | Team members must be within delta of the best model for that cluster |
| P4 Coverage plus readout | LLMRouterBench (Jan 2026): large gap to the per-query oracle, driven by missing the one model that is right | Coverage-greedy team selection; minority answers are kept and verified |
| P5 Combine weak verifiers | Weaver (NeurIPS 2025): weighted ensembles of weak verifiers beat majority voting and shrink the generation-verification gap | Verifier fusion with per-domain true and false positive rates |
| P6 Stop early | DeepConf (ICLR 2026): confidence-aware early termination saves large shares of tokens at matched accuracy | Statistical stop rule; confidence weighting when log-probabilities exist |
| P7 Separate roles, fresh context | Cursor (Jan 2026): planners create tasks, workers finish them without coordinating, a judge decides to continue, fresh starts fight drift. Anthropic research system: lead agent plus parallel subagents that compress results | Planner, workers, cycle judge, handoff file, recursive sub-planners |
| P8 Tokens buy performance, cache makes it cheap | Anthropic: token usage explains most of the performance variance on BrowseComp; Manus: KV-cache hit rate is the key production metric | Spend tokens on hard parts, keep prefixes stable for caching |
| P9 Design against known failures | MAST (NeurIPS 2025): 14 failure modes in 3 groups (specification, inter-agent misalignment, verification) | Task contracts, shared schemas, independent executable checks (section 9) |

## 3. Data types (pydantic models in `engine/state.py`)

```python
class TriageResult(BaseModel):
    domain: Literal["math","code","science","knowledge","writing","analysis","research",
                    "chat","files","creative","planning","other"]
    task_type: Literal["qa_short","qa_long","solve","generate","edit","transform","plan","converse"]
    answer_type: Literal["number","expression","choice","code","short_text","long_text","structured","artifact"]
    difficulty: float            # 0.0 easy .. 1.0 very hard
    verifiability: Literal["exec","checkable","judge_only"]
    needs_tools: list[str]       # e.g. ["web_search","code_exec"]
    output_kind: Literal["chat","file","artifact","mixed"]
    multi_step: bool             # needs a plan with several tasks
    time_sensitive: bool         # facts that change; needs search
    personal: bool               # uses memory or user files (never semantic-cached)
    cluster_id: int              # nearest query cluster (router statistics live per cluster)
    language: str                # BCP-47, answer in this language
    confidence: float            # triage confidence 0..1

class TierDecision(BaseModel):
    tier: Literal["T0","T1","T2","T3","T4","T5"]
    value_usd: float             # V: value of a correct answer (04 M8)
    max_cost_usd: float          # hard cap for this run (user budget wins)
    max_latency_s: float
    k_max: int                   # max proposals
    first_wave: int              # proposals launched in parallel at start
    allow_escalation: bool       # may call a stronger referee
    allow_cross_exam: bool

class Candidate(BaseModel):
    id: str; model: str; strategy: str; effort: str
    text: str                    # full answer as written
    final: str | None            # extracted final answer (canonical string) for short types
    summary: str                 # <= 120 tokens: how it got there (for readout and bus)
    citations: list[Citation] = []
    tool_trace_id: str | None = None
    usage: Usage                 # input, cached, output, reasoning tokens, usd, latency_ms
    confidence: float | None     # token-level confidence if logprobs available

class VerifierResult(BaseModel):
    candidate_id: str; verifier: str; group: str   # group = independence group (04 M6)
    verdict: Literal["pass","fail","abstain"]
    score: float | None; notes: str; evidence_ref: str | None
    usage: Usage

class AnswerCluster(BaseModel):
    key: str                     # canonical answer key
    members: list[str]           # candidate ids
    log_odds: float              # current evidence total
    p: float                     # posterior P(this cluster is correct)

class RunState(BaseModel):
    triage: TriageResult; tier: TierDecision
    candidates: dict[str, Candidate] = {}
    clusters: dict[str, AnswerCluster] = {}
    verifications: list[VerifierResult] = []
    spend_usd: float = 0.0; elapsed_s: float = 0.0
    actions: list[ActionRecord] = []
    stop_reason: str | None = None
```

## 4. Pipeline stages

### 4.1 Triage (`engine/triage.py`)

Goal: fill `TriageResult` in under 300 ms for most messages, without a model call when possible.

Inner steps:

1. **Rules pass (free):** detect code blocks, math symbols and LaTeX, multiple-choice pattern, URLs, file attachments, words like "latest/today/price/news" (time-sensitive), "make a PDF/slides/spreadsheet/app" (output_kind), greetings (chat).
2. **Embedding pass (about $0.00001):** embed the message (cache by hash), find nearest cluster centroid and the 20 nearest labeled exemplars (pgvector). Take a weighted vote for domain, answer_type, verifiability; cluster prior difficulty = 1 minus the cluster's best-model accuracy.
3. **Small-model pass (only if confidence < 0.7):** call the triage model with `prompts/hive/triage.md` (strict JSON, max 120 output tokens, no reasoning).
4. **Combine:** `difficulty = clip(0.5*cluster_prior + 0.3*llm_rating + 0.2*feature_score)`. Feature score uses length, number of sub-questions, presence of proofs or multi-part code.
5. **Emit** event `run.triage` (shown in the Thinking panel as one line: "Math, hard, checkable by code").

Output: `TriageResult`. Cache: `cache:triage:{sha256(normalized_text)}` 7 days (only for messages without attachments or history dependence).

### 4.2 Tier policy (`engine/tiers.py`)

| Tier | Name | What runs | Typical cost (Dec 2026 prices) |
|---|---|---|---|
| T0 | Cache | Exact or semantic cache answer | about $0 |
| T1 | Direct | One best-value model, low effort | under $0.001 |
| T2 | Checked single | One model, then cheap checks; escalate to T3 if checks fail or P(correct) < tau | $0.001 to $0.01 |
| T3 | HIVE ensemble | Coverage team, adaptive stop, weighted readout | $0.005 to $0.08 |
| T4 | HIVE deliberate | T3 plus cross-examination and optional referee | $0.02 to $0.40 |
| T5 | Agentic plan | Planner, workers, judge; T3 consults for hard sub-questions | $0.05 to $5 |

Policy table (defaults in `config/hive.yaml`, learned later in P11):

| User mode | Rule |
|---|---|
| Auto | multi_step or output_kind in {file, artifact} with more than one part: T5. Else difficulty < 0.30: T1 (T2 if verifiability = exec). 0.30 to 0.65: T2. 0.65 to 0.85: T3. 0.85 and up, or high stakes flag: T4 |
| Fast | Cap T2. Never T3+ |
| Think | At least T2, cap T3 |
| Deep | T4 |
| Agent | T5 |

Value of a correct answer V (04 M8), defaults: Fast $0.01, Auto $0.05 x (1 + 4 x difficulty), Think $0.20, Deep $1.00, Agent $0.50 per task. The user's budget caps always win over V.

### 4.3 Proposals (`engine/proposer.py`, `engine/strategies.py`)

A proposal = (model, strategy, effort). Diversity comes from two sources:

1. **Vendor diversity:** different training data, different blind spots (lower error correlation, 04 M4).
2. **Strategy diversity (in-model diversity):** the same strong model asked to solve in a different way.

| Strategy id | Instruction core (full text in `prompts/hive/proposer.md`) | Best for |
|---|---|---|
| `direct` | Solve, then state the final answer in the required format | All |
| `plan_solve` | Write a short plan, then execute it step by step | Multi-part problems |
| `pot` (program of thought) | Write Python that computes the answer, run it with `code_exec`, report | Math, data, counting |
| `backward` | Start from what the answer must satisfy, work backwards, check | Proofs, puzzles |
| `skeptic` | Assume the obvious answer may be a trap; find it; then solve | Tricky questions |
| `retrieve_first` | Search or read the documents first; answer only from evidence | Time-sensitive, knowledge, files |
| `analogy` | Recall a solved similar problem; adapt the method | Science, olympiad |

Selection: the router treats each (model, strategy) pair as one "arm" with its own statistics per cluster (05 section 5). Team selection is coverage-greedy (04 M9):

```python
def select_team(cluster, arms, V, k_max, delta=0.05):
    best = max(arms, key=lambda a: a.acc[cluster] - a.cost[cluster] / V)
    eligible = [a for a in arms if a.acc[cluster] >= best.acc[cluster] - delta]   # Self-MoA guard
    team, covered = [best], set(best.solved[cluster])                             # solved = dev question ids
    while len(team) < k_max:
        gain = lambda a: len(set(a.solved[cluster]) - covered) / n_dev[cluster]   # coverage gain
        nxt = max((a for a in eligible if a not in team), key=lambda a: gain(a) * V - a.cost[cluster], default=None)
        if nxt is None or gain(nxt) * V - nxt.cost[cluster] <= 0:
            break
        team.append(nxt); covered |= set(nxt.solved[cluster])
    return team   # ordered: first element runs first
```

Cold start (no dev data for a cluster): use the global ranking of arms by quality-per-dollar, prefer one arm per vendor, and mark the run for exploration (bandit, 05 section 6).

Proposal contract (every proposer prompt ends with this): put the final answer on the last line as `FINAL: <answer>` for short answer types; for code, one fenced block with the full solution; for long text, the full text then `CHECKLIST:` with the requirements it believes it met.

### 4.4 Canonicalization and clustering (`engine/canonicalize.py`)

Turn many answers into a few answer groups, so votes can be counted.

| answer_type | Canonical key | Equivalence test |
|---|---|---|
| number | decimal string with tolerance class (exact for integers, relative 1e-6 for floats, keep units separately) | numeric compare plus unit conversion (pint) |
| expression | sympy `srepr` of simplified form | `sympy.simplify(a - b) == 0`, fallback numeric sampling at 5 random points |
| choice | option letter | direct |
| short_text | lowercase, trimmed, articles removed, number words to digits | string equal, else embedding cosine > 0.92 plus judge on ties |
| code | hash of normalized AST (Python) or behavior signature (outputs on generated tests) | same outputs on all tests |
| structured | sorted JSON | field-by-field equal |
| long_text | none (no clustering) | handled by rubric readout |

### 4.5 Verifiers (`engine/verifiers/`)

All verifiers implement:

```python
class Verifier(Protocol):
    id: str            # "exec_math", "judge_rubric:claude-haiku-5.5", ...
    group: str         # independence group: "exec", "judge:anthropic", "judge:deepseek", "consistency", "confidence"
    def applies(self, triage: TriageResult, cand: Candidate) -> bool: ...
    def cost_estimate(self, cand: Candidate) -> float: ...
    async def run(self, state: RunState, cand: Candidate) -> VerifierResult: ...
```

| Id | What it does | Applies when | Cost |
|---|---|---|---|
| `exec_math` | Re-computes the answer with Python and sympy from an independent short program; checks stated constraints (integer, range, units) | number, expression | sandbox seconds |
| `exec_code` | Runs given tests plus tests generated by a different model family; static checks (ruff, mypy or tsc) | code | sandbox seconds + 1 cheap call |
| `back_substitute` | Plugs the answer into the original equations or conditions | math with equations | sandbox |
| `format` | Schema, regex, length, language, required sections, valid option | all | free |
| `citations` | Fetches cited pages or document pages; checks quoted spans and that claims are supported | cited answers | fetch + cheap judge |
| `consistency` | Vote share of the cluster among independent proposals | short types | free |
| `confidence` | Mean token log-probability of the final-answer span (DeepConf style) when the provider returns logprobs | when available | free |
| `judge_pairwise` | Cheap model from a *different family than both authors* compares two solutions, both orders, with evidence | ties between top clusters | 2 cheap calls |
| `judge_rubric` | Cheap cross-family judge scores long text on a rubric derived from the user's requirements | long_text, artifact | 1 cheap call |
| `grounding` | Searches the web or documents and checks support for the key claim | knowledge, time-sensitive | 1 search + 1 cheap call |
| `render` | Builds the artifact (PDF, PPTX, HTML), checks it opens, page count, no errors in console | artifact | sandbox |

Rules:

1. Run all **free** verifiers on every candidate immediately.
2. Run **paid** verifiers only when the VOC rule says so (section 4.7).
3. A judge must never share a family with the candidate it judges (self-preference bias).
4. Every verifier has calibration numbers per domain: true positive rate a and false positive rate b (04 M6). Unknown verifiers start at a = 0.7, b = 0.3 and are not trusted for stopping until 50 labeled cases exist.

### 4.6 Readout (`engine/readout.py`)

**Short answers (number, expression, choice, short_text, structured):**

```python
def posterior(state):
    for c in state.clusters.values():
        prior = sum(w_model(m.model, cluster) * conf(m) for m in members(c))   # weighted vote
        c.log_odds = log(prior + eps) - log(total_prior - prior + eps)
        for g, results in group_by_independence(verifications_for(c)):         # one vote per group
            c.log_odds += kappa * mean(llr(r) for r in results)               # kappa = 0.7 shrink
    probs = softmax([c.log_odds for c in clusters] + [log_odds_none])          # keep a "none is right" mass
    return probs
```

`llr(r)` is `ln(a/b)` for pass and `ln((1-a)/(1-b))` for fail (04 M6). The "none" option keeps the system honest when all answers are weak; if it wins, the controller escalates or answers with stated uncertainty.

If the top two clusters are within 0.15 probability and VOC allows, run `judge_pairwise` (both orders) and update.

**Code:** choose the candidate with the highest test pass rate; ties go to dual agreement (candidates whose behavior matches the most other candidates' behavior on generated tests), then to the shorter, lint-clean solution.

**Long text:** each candidate gets rubric scores from two cross-family judges. Pick the best. Then optional **controlled patch**: the synthesizer may add points from other candidates only if (a) at least two candidates state the point and (b) no verifier flagged it. It may not rewrite the chosen answer's core. This avoids the "average of everything" problem.

**Artifact:** render check must pass; then rubric judge on a screenshot or text extraction; then requirement checklist.

### 4.7 The VOC loop (`engine/controller.py`, `engine/voc.py`, `engine/stopping.py`)

One rule decides every next step: do the action with the highest `net = dP * V - cost` if `net > 0`; otherwise stop. (04 M8.)

```python
async def hive_solve(run: Run) -> FinalAnswer:
    state = RunState(triage=run.triage, tier=run.tier)
    team = router.select_team(run.triage.cluster_id, arms_for(run), run.tier.value_usd, run.tier.k_max)
    pending = [launch_proposal(state, arm) for arm in team[: run.tier.first_wave]]   # parallel first wave
    queue = team[run.tier.first_wave:]
    while True:
        evt = await next_completed(pending, bus=run.bus)            # candidate, verifier, or bus insight
        apply(state, evt)                                           # cluster, free verifiers, posterior
        if stopping.confident(state):                               # 04 M7: P(top) >= tau_tier
            state.stop_reason = "confident"; break
        if state.spend_usd >= run.tier.max_cost_usd or over_time(state):
            state.stop_reason = "budget"; break
        actions = voc.enumerate(state, queue)                       # next proposal, paid verifier, cross-exam, escalate
        best = max(actions, key=lambda a: a.net, default=None)
        if best is None or best.net <= 0:
            if not pending: state.stop_reason = "no_positive_value"; break
            continue                                                # wait for in-flight work
        pending.append(execute(state, best))
    await cancel_unneeded(pending, reason="answer_verified")        # broadcast stop on the Thought Bus
    return readout.final(state)
```

`dP` for each action comes from the gain model (`voc.expected_gain`), a table learned from logged runs and offline replays, keyed by (tier, domain, answer_type, posterior bucket, agreement pattern, action type). Before data exists, defaults from 04 M8 are used.

Stop thresholds tau by tier: T2 0.80, T3 0.90, T4 0.95. They are on the *calibrated* probability (calibration job in P11).

### 4.8 Targeted cross-examination (`engine/deliberation.py`)

Trigger (all must hold):

1. Two clusters each have p >= 0.20 (real disagreement, possible correct minority).
2. At least one paid verifier result exists that separates them, or the answer type is exec-checkable.
3. VOC net value of a cross-exam round > 0.

Protocol for one round (prompt: `prompts/hive/cross_examiner.md`):

1. Each top-cluster author gets: the question, its own solution summary, the other solution summary, and the *evidence* (failed test output, numeric mismatch, judge notes). Not the other model's name.
2. It must (a) find the first step where the solutions diverge, (b) check that step independently, preferably with `code_exec`, (c) output `VERDICT: keep|switch`, `FINAL:` and `DECISIVE_CHECK:` (the one check that decides).
3. The decisive checks are executed by the system (they are code or equations), and their results enter the readout as a new verifier group `crossexam_exec`.

Max 2 rounds. Stop earlier if the posterior passes tau. Research shows gains plateau after 2 to 3 rounds and later rounds remove useful minority answers.

### 4.9 Escalation (`engine/escalation.py`)

If the final posterior is below tau and `allow_escalation`, the referee (strongest allowed model, high effort) receives the question, the top two candidates with evidence, and must either pick one with a decisive check or solve from scratch. Referee output is treated as a new candidate plus a strong judge result. HIVE-Open uses Kimi K3.1 Pro (or the best open model of the day) as referee; HIVE-Max may use a frontier model.

### 4.10 Agentic planning tier T5 (`engine/planner/`)

Inspired by Cursor's planner, worker and judge pipeline and Anthropic's lead agent with subagents.

**TaskGraph** (stored in `run_plans.graph` as JSON, every change is a new version):

```json
{
  "goal": "Make a 10-slide deck comparing solar and wind for a small business",
  "success_criteria": ["10 slides", "costs with sources", "recommendation slide"],
  "constraints": {"budget_usd": 1.5, "deadline_s": 900, "deliverables": [{"kind": "pptx", "name": "solar-vs-wind.pptx"}]},
  "milestones": [
    {"id": "M1", "title": "Research", "done_when": "cost and output numbers for both, each with a source"},
    {"id": "M2", "title": "Build deck", "done_when": "pptx renders, 10 slides, no empty placeholders"}
  ],
  "tasks": [
    {"id": "T1", "milestone": "M1", "title": "Solar costs 2026", "kind": "research",
     "spec": "Find installed cost per kW and typical yield for small business rooftop solar...",
     "inputs": [], "outputs": ["note:T1"], "depends_on": [], "tools": ["web_search", "web_fetch"],
     "skills": ["deep-research-report"], "effort": "medium", "done_when": "3 numbers with URLs",
     "status": "ready", "attempts": 0}
  ],
  "version": 1
}
```

**Loop (`planner.run`):**

1. **Plan:** planner model writes milestones for the whole goal but details only the next 3 to 6 tasks (rolling wave). Long steps (milestones) and short steps (tasks), like Cursor.
2. **Approve:** if estimated cost > the user's auto-approve limit or a task uses a risky tool, show the plan card and wait (versioned approval from v3).
3. **Schedule:** all `ready` tasks whose dependencies are `done`, up to `max_parallel` (default 4).
4. **Work:** each worker starts with a *fresh* context: worker system prompt, task card, inputs by reference (files and notes in the workspace, not pasted), skill shortlist. It runs a tool loop (max 25 turns) and returns `TaskResult {status, summary <= 250 tokens, outputs, evidence, confidence, issues}`. Workers do not talk to the planner during work; they only publish insights to the Thought Bus.
5. **Check task:** run the task's `done_when` check, executable when possible, else the task judge (different family than the worker).
6. **Cycle judge** (`task_judge.py`) after each wave: `continue | replan | done | ask_user`, with a reason. It sees the goal, criteria, plan, and task summaries, never raw transcripts.
7. **Replan:** the planner edits the graph with patch operations (`add_task`, `update_task`, `remove_task`, `add_milestone`). If scope or cost changes more than 30%, ask for approval again.
8. **Fresh start:** every 5 cycles, the planner's context is rebuilt from `handoff.md` (goal, decisions, plan, open issues), which fights drift and tunnel vision.
9. **Sub-planners:** a milestone with more than 8 tasks may get its own sub-planner (recursion depth max 2).
10. **Assemble:** builder workers create deliverables with the artifact builders; `render` verifier must pass.
11. **Report:** final message = short summary, deliverables as artifacts, sources, cost.

Workers may call `consult_hive(question, answer_type)` to run a T3 ensemble on a hard sub-question, so planning and ensembling work together.

### 4.11 Final answer (`engine/finalize.py`)

1. Format to the user's language and the answer style rules (`prompts/hive/answer_style.md`).
2. Attach citations (documents with page numbers, web with URLs).
3. Attach artifacts (created during the run) with their panel ids.
4. Show the readout explanation in the Thinking panel: "3 models proposed; answers 42 (2 models, passed code check) vs 41 (1 model, failed code check). Chose 42. P = 0.97."
5. Emit `answer.completed`, a final `cost.update`, and `run.completed` (which carries the total cost).
6. If confidence is low, say so plainly in the answer.

## 5. Thought Bus use inside HIVE

Details in 07-thought-bus.md. Two policies:

- **Independent phase (proposals):** agents may share *evidence only* (facts found, test results, constraints discovered), never candidate final answers. Sharing answers early makes agents copy each other, raises error correlation and destroys the value of voting.
- **Deliberation and planning phases:** candidates and evidence may be shared.
- **Stop broadcast:** once the posterior passes tau, all in-flight proposals for that question get a `stop` note and are cancelled at their next checkpoint.

## 6. Defaults (`config/hive.yaml`, excerpt)

```yaml
tiers:
  T2: {k_max: 1, first_wave: 1, tau: 0.80, escalate_to: T3}
  T3: {k_max: 5, first_wave: 2, tau: 0.90, cross_exam: false}
  T4: {k_max: 7, first_wave: 3, tau: 0.95, cross_exam: true, max_rounds: 2, referee: true}
  T5: {max_parallel: 4, max_worker_turns: 25, fresh_start_every: 5, replan_approval_change: 0.30}
team:
  delta_quality: 0.05        # Self-MoA guard: team members within 5 points of the best arm
  require_vendor_diversity: true
readout:
  kappa_shrink: 0.7
  pairwise_judge_margin: 0.15
  none_prior_log_odds: -2.0
verifiers:
  trust_after_labeled: 50
  default_tpr: 0.7
  default_fpr: 0.3
value_usd: {fast: 0.01, auto_base: 0.05, auto_per_difficulty: 0.20, think: 0.20, deep: 1.00, agent_task: 0.50}
```

## 7. What gets logged for learning (table `engine_decisions`)

For every action: run id, state features (tier, domain, answer_type, posterior bucket, agreement pattern, spend so far), action type and arm, predicted dP, predicted cost, actual cost, and later the realized effect (did the final answer change, was it correct when a label exists). This feeds the gain model, router statistics and verifier calibration (P11).

## 8. Offline replay simulator (research and tuning)

Run every arm once on every dev question and store all candidates, verifier results and costs (`evals/replay_store`). Any policy (different V, tau, team sizes, verifier sets) can then be simulated without new API calls by replaying stored outputs. This gives full accuracy-cost curves for ablations at almost zero extra cost and is the main research tool for the paper.

## 9. Failure modes and guards (MAST-aligned)

| MAST group | Typical failure | Guard in HIVE |
|---|---|---|
| Specification | Task or role unclear, missing done-condition | Task cards are schema-validated; every task has `done_when`; proposals have a strict output contract |
| Specification | Step repetition, loss of history | Step keys and idempotency; handoff file; append-only context |
| Inter-agent misalignment | Agents ignore others' inputs, withhold info, derail | Shared TaskGraph state; Thought Bus with ranked notes; workers do not negotiate |
| Inter-agent misalignment | Herding, copying the majority | Evidence-only sharing during proposals; independence groups in readout |
| Verification | No or weak verification, premature stop | Executable checks first; calibrated verifiers; tau on calibrated probability; judge from another family |
| Verification | Incorrect verification | Verifier true and false positive rates measured per domain; shrinkage kappa; "none" option |

## 10. What is new here (for the paper)

1. A single value-of-computation rule that unifies routing, sampling, verification, debate and escalation for heterogeneous LLMs.
2. Coverage-first team selection with a quality guard, learned per query cluster.
3. Verifier fusion with independence groups and calibrated rates, applied to cross-vendor ensembles.
4. Phase-aware sharing (evidence-only during proposals) on a tool-mediated Thought Bus.
5. A replay-based evaluation method that produces full Pareto curves for policies at almost no extra cost.
