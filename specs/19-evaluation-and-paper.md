# 19. Evaluation plan and paper plan

The paper lives or dies on one chart: accuracy (y) against cost per task (x, log scale), with HIVE above every other system at every price. This file says how to produce that chart honestly.

## 1. Research questions and hypotheses (pre-register these)

| Id | Question | Hypothesis (to test, not to assume) |
|---|---|---|
| RQ1 | Can a team of open-weight models match a frontier model at lower cost? | H1: HIVE-Open reaches the accuracy of a same-price-class frontier model at 1/3 of its cost or less on verifiable benchmarks |
| RQ2 | Is HIVE on the Pareto frontier? | H2: no single model or router dominates HIVE at any budget point |
| RQ3 | Which parts matter? | H3: verification-aware readout and coverage selection give the largest gains; debate adds little without evidence |
| RQ4 | Does tool-mediated thought sharing help? | H4: evidence-only sharing reduces redundant tokens by 20% or more on decomposable tasks with no accuracy loss |
| RQ5 | Does VOC stopping save tokens? | H5: at least 40% fewer output tokens than fixed-k self-consistency at equal accuracy |
| RQ6 | Where does it fail? | Failure taxonomy by MAST category and by "no model knew" (coverage failure) vs "chose wrong" (readout failure) |

Register hypotheses, metrics and the test split on OSF before running the test split.

## 2. Benchmark basket (verifiable first)

Choose recent, contamination-resistant sets. Freeze the exact versions and item ids in `evals/datasets/manifest.yaml`.

| Family | Benchmarks (pick per budget) | Scoring | Why |
|---|---|---|---|
| Math | AIME 2026 (I and II), HMMT February 2026, a hard subset of Omni-MATH | exact answer | Released after most training cutoffs; exec-checkable |
| Science | GPQA Diamond; HLE text-only subset or HLE-Diamond (1,000 refined questions, Sept 2026) | exact choice or answer | Hard reasoning and knowledge |
| Code | LiveCodeBench problems released after 2026-06-01; a 100-task SWE-bench Verified or SWE-bench Pro subset | hidden tests | Exec-checkable; agentic coding |
| Agentic web | BrowseComp-Plus (fixed corpus, reproducible) or a GAIA validation subset | exact answer | Tools and research |
| Factuality | SimpleQA Verified | exact + judge | Tests the "no model knows it" limit |
| Instruction following | IFBench | programmatic checks | Format control |
| Documents | FinanceBench or a long-document QA set (AA-LCR style) | exact + citation check | Our PDF Q&A feature |
| Data analysis | DABStep or a DataAnalytics benchmark subset | exact | Code + data |
| Open-ended (secondary) | Arena-Hard style prompts with 2 cross-family judges | judge win rate | Only as a secondary result; judges are biased |

Splits: for each set, 30% dev (tuning, router statistics, calibration), 70% test (touched once per frozen system version). Canary items (with known answers created by us) detect leakage in the pipeline.

## 3. Systems compared

| Group | Systems |
|---|---|
| Single open models | Each pool model at its best effort (Kimi K3.1 Pro, DeepSeek V4.1 Flash, GLM-5.3, MiMo V2.6 Pro, DeepSeek V4 Pro, Qwen, MiniMax) |
| Single frontier models | Claude Opus 5.5, Claude Sonnet 5.5, GPT-6.1 Sol, Gemini 4 Argon; Claude Fable 5.2 and GPT-6 Astra on a subset if budget allows |
| Test-time scaling baselines | Self-consistency@k of the best open model (k matched to HIVE cost), DeepConf-style weighted voting where logprobs exist |
| Multi-agent baselines | Mixture-of-Agents (mixed open models), Self-MoA (best open model), multi-agent debate (3 agents, 2 rounds), v3 Thinker (our old system) |
| Routers | Best-single oracle by benchmark, RouteLLM-style router, Avengers-Pro style cluster router (reimplemented on our pool), OpenRouter Auto router, OpenRouter Fusion router (open-model panel and default panel) |
| Ours | HIVE-Open (open pool only), HIVE-Max (open pool + frontier referee under 10% of items), each at several V values to trace a curve |

Cost matching: every baseline is also run at a budget equal to HIVE's average cost for that benchmark where the method allows (k for self-consistency, panel size for MoA).

## 4. Protocol

1. Model versions pinned by dated slugs; record the concrete `response.model` and provider of every call.
2. Temperatures: provider defaults for reasoning models; 0.7 for sampling-based baselines; same seeds list `[11, 23, 47]`.
3. Same instructions template for all systems for answer format (`FINAL:` contract), so scoring is fair.
4. Same tool access for all agentic systems (web search provider, sandbox).
5. Costs from provider-reported usage, reconciled with the OpenRouter generation API. Report list-price cost and the actual paid cost (with cache discounts) separately.
6. Timeouts: 15 minutes per item (agentic), 5 minutes otherwise; a timeout counts as wrong.
7. Judges (only for open-ended and claim checks) are from a family not used by the evaluated answer; report judge agreement with a 100-item human-labeled sample.

## 5. Metrics

| Metric | Definition |
|---|---|
| Accuracy | final answer correct (per benchmark scorer), mean over items, 95% bootstrap CI |
| Cost per task | mean dollars per item, list and actual |
| Cost per solved task | total dollars / correct items (04 M13) |
| Gain at matched cost | accuracy difference vs. best single model at the same cost (interpolated on its effort curve) |
| Pareto distance | distance of a system to the empirical frontier of all systems (0 = on the frontier) |
| Area under accuracy-log(cost) curve | over a common cost range |
| Tokens | output, reasoning, cached share |
| Latency | p50, p95 per item |
| Coverage and headroom | coverage of the team, headroom H (04 M5), recovered share |
| Calibration | expected calibration error of HIVE's reported confidence |

## 6. Ablations (run with the replay simulator where possible)

| Ablation | Change |
|---|---|
| A1 no triage | fixed tier T3 for all |
| A2 random team | same size, random eligible arms |
| A3 homogeneous | best single model with strategy diversity only (Self-MoA style) |
| A4 no quality guard | delta = infinity (weak models allowed) |
| A5 vote only | no verifiers, plain majority |
| A6 unweighted verifiers | all verifier weights equal |
| A7 no adaptive stop | fixed k |
| A8 no cross-exam | T4 without deliberation |
| A9 open debate | replace cross-exam by standard debate (opinions, no evidence) |
| A10 no Thought Bus | off; evidence-only; evidence + candidates; no stop broadcast |
| A11 no cache layout | role first (v3 layout), measure cost |
| A12 compact reasoning off | Chain-of-Draft disabled |
| A13 V sweep | V in {0.01, 0.03, 0.1, 0.3, 1, 3} dollars to trace the curve |

**Replay simulator:** run every arm once per dev and test item (with its verifiers) and store outputs. Policies are then simulated by replaying stored outputs. For the paper, the main HIVE numbers must also be confirmed by live runs on the test split (replay is for curves and ablations).

## 7. Statistics

- Paired bootstrap (10,000 resamples) for accuracy differences; McNemar for paired correctness (04 M13); Holm correction across benchmarks.
- Report every number with a 95% CI. No cherry-picking: all benchmarks in the manifest are reported.
- Contamination checks: performance on items released before vs. after each model's cutoff; n-gram overlap tests where data is public.

## 8. Evaluation budget (estimate; re-check with live prices)

Assumptions: about 3,000 test items total; HIVE-Open average $0.03 per item; arms for replay 10 x $0.01 per item; frontier singles about $0.10 to $0.40 per item on hard sets; 3 seeds for stochastic systems.

| Part | Estimate |
|---|---|
| Replay store (10 arms, dev + test, with verifiers) | about $400 to $600 |
| HIVE live confirmations (3 seeds) | about $300 |
| Open single and sampling baselines | about $300 |
| Frontier singles (one seed, subsets for the most expensive) | about $1,500 to $3,000 |
| Routers, MoA, debate, Fusion | about $500 to $1,000 |
| **Total** | **about $3,000 to $5,200** |

## 9. Paper outline

**Working title:** "Buying Intelligence Wisely: Value-of-Computation Orchestration of Heterogeneous Open LLMs"

1. Introduction: the cost-accuracy problem; why ensembles often fail (vote vs debate, mixing weak models, router failures); our idea in one figure.
2. Related work: test-time scaling and self-consistency; mixture-of-agents and Self-MoA; multi-agent debate and its limits; routers (RouteLLM, Avengers, LLMRouterBench); verifiers and weak supervision (Weaver); confidence-based early stopping (DeepConf); agentic orchestration (Anthropic research system, Cursor planners, Kimi Agent Swarm); metareasoning (value of computation).
3. Method: triage and compute ladder; coverage-first team selection with quality guard; verifier fusion with independence groups; VOC loop; targeted cross-examination; Thought Bus; cache-aligned layout.
4. Theory: when diversity helps (correlation and quality guard), headroom bound, stopping rule, VOC optimality under myopic assumptions.
5. Experimental setup (sections 2 to 4 here).
6. Results: main Pareto plots per family; table at matched cost; HIVE-Max results.
7. Ablations and analysis: what matters; coverage vs readout failures; MAST categories; cost breakdown by role; latency.
8. Limitations: knowledge recall ceiling, benchmark coverage, provider drift, judge bias, cost of evaluation.
9. Conclusion and release: code, traces, replay store, skills library.

Figures: (1) system overview; (2) Pareto curves for each family; (3) cost breakdown by role and cache savings; (4) headroom and recovered share; (5) ablation bars; (6) stopping behavior (samples used vs. difficulty).

## 10. Venue plan (honest)

| Step | Target | When |
|---|---|---|
| Preprint + code + replay store | arXiv, GitHub | as soon as G4 passes |
| Conference paper | NeurIPS 2027 (deadline expected around May 2027) or ICLR 2028 | first submission |
| Journal version | Nature Machine Intelligence (JIF 29.8, Q1) or IEEE TPAMI | after conference reviews |
| Nature (JIF 56.1) | only if results are broad and surprising, for example consistent dominance across all families at a fraction of frontier cost | optional |

## 11. Timeline (from start of build)

| Weeks | Milestone |
|---|---|
| 1 to 4 | Phases P0 to P3 (foundations, data, LLM layer, context) |
| 5 to 8 | P4 to P6 (tools, skills, HIVE v1) + dev-set replay store; gate G1 |
| 9 to 11 | P7 to P8 (planner, Thought Bus, files); gate G2 |
| 12 to 14 | P9 to P10 (artifacts, frontend) |
| 15 to 16 | P11 (learning loop); gate G3 |
| 17 to 20 | P12 full evaluation on test split; writing; gate G4 |
| 21 | Preprint and release |
