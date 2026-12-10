# 00. Goals and reality check

Version 4.0 (HIVE). Date: 2026-12-10. Status: design approved for build.

This file says what we are building, what we can honestly claim, and how we will know if we succeeded. Read it first.

## 1. The goal in one sentence

Build an assistant that answers like the best closed models (Claude, GPT, Gemini) but costs much less, by making several cheaper models think together in a smart way, check each other with real tests, and stop as soon as the answer is clearly right.

Simple picture: a hospital. A triage nurse looks at each patient first. A cold goes to one doctor. A hard case goes to a small panel of doctors from different schools. Lab tests decide who is right, not the loudest doctor. The head doctor stops ordering tests when the answer is clear, because every test costs money.

## 2. What "better" means (measurable)

| Target | Metric | Pass line |
|---|---|---|
| T1 Accuracy at lower cost | Accuracy on a fixed basket of verifiable benchmarks vs. one frontier model at equal or lower $ per task | HIVE-Open matches the frontier model of the same price class (for example GPT-6.1 Sol or Claude Sonnet 5.5) at 1/3 of its cost or less |
| T2 Pareto frontier | Accuracy vs. cost curve | No single model and no tested router has both higher accuracy and lower cost than HIVE on the basket |
| T3 Token efficiency | Output tokens per solved task vs. naive self-consistency | At least 40% fewer tokens at the same accuracy |
| T4 Beat the best single open model | Accuracy at equal cost | +3 points or more on at least 4 of 6 benchmark families |
| T5 Product speed | Time to first token, Auto mode, easy questions | p50 under 1.5 s |
| T6 File Q&A speed | Upload of a 50-page text PDF to first streamed answer | p50 under 4 s |

"HIVE-Open" means only open-weight models (Kimi, DeepSeek, GLM, Qwen, MiniMax, MiMo and similar). "HIVE-Max" means the same engine plus an optional strong referee model used on a small share of hard questions (target: under 10% of questions).

## 3. Honest limits (please read)

1. **Beating every frontier model on every benchmark is not realistic.** On December 2026 leaderboards the top closed model (Claude Fable 5.2) is far ahead on the hardest tests, and the best open model is roughly a few months behind on broad indexes. Orchestration can close part of that gap on questions where answers can be checked (math, code, science multiple choice, data analysis). It helps much less on pure knowledge recall: if no model in the team knows a fact, voting cannot create it.
2. **Multi-agent systems often fail to beat a single good model.** Published work in 2025 and 2026 shows three repeated facts: (a) most of the gain of "debate" comes from simple voting, (b) mixing weak models with a strong one often lowers quality, (c) many routers, including commercial ones, do not beat the best single model. Your current repo saw the same thing: teams did not beat Simple. The new design is built around these facts, not against them (see 03-hive-engine.md).
3. **Cheap per token is not cheap per answer.** A cheap model that thinks 30,000 tokens can cost more than an expensive model that thinks 2,000. We always measure dollars per solved task, never price per token alone.
4. **Your OpenRouter key could not be tested from the build machine** (the network blocked openrouter.ai). All prices and scores in these specs are a December 2026 snapshot from public pages. The system must read live prices from the OpenRouter models API at runtime and the evaluation must re-measure everything.

## 4. The journal question (impact factor over 50)

Plain facts (JCR 2025 data, released June 2026):

| Venue | Type | Impact factor | Fit for this work |
|---|---|---|---|
| Nature | General science journal | 56.1 | Only for a result that matters to all of science. Very hard for an orchestration system. |
| Nature Machine Intelligence | AI journal, Q1 | 29.8 | Good fit for a strong, careful, open-source result with deep analysis |
| IEEE TPAMI | AI journal, Q1 | about 18.6 (2024 data) | Good fit for the extended method paper |
| NeurIPS, ICML, ICLR | Top ML conferences | No impact factor (conferences) | Where most top ML work is published first |

So "impact factor over 50" means Nature itself. No AI-specialist journal is that high. The realistic and strong path:

1. Publish code, traces and an arXiv preprint as soon as T1 to T4 pass on frozen test sets.
2. Submit the method paper to a top ML conference (NeurIPS 2027 or ICLR 2028).
3. Submit the extended journal version to Nature Machine Intelligence (Q1, IF 29.8). Only consider Nature if the results are clearly broad and surprising (for example: open models together beat the best closed model on most of a large, contamination-free benchmark suite at a fraction of the cost, with strong statistics).

People get excited by three things: a clear chart where your curve sits above everyone else's at every price, open code they can run, and numbers they can reproduce. The evaluation plan (19-evaluation-and-paper.md) is built for exactly that.

## 5. What we claim as new (research contributions)

1. **Value-of-Computation orchestration (VOC loop).** Each next step (ask another model, run a check, start a short debate, call a stronger model, or stop) is chosen by one rule: is the expected accuracy gain worth its dollar cost? Classic metareasoning, applied to a heterogeneous model pool.
2. **Coverage-first team selection.** Pick models that solve *different* questions (union of what they get right), not just the models with the highest single score, and only among models close to the best for that question type.
3. **Verification-aware readout.** The final answer is chosen by combining several weak checkers (code execution, math checks, format checks, cheap judges, confidence) with learned weights, not by an LLM "composer" that averages opinions.
4. **Tool-mediated thought sharing (Thought Bus).** Agents from different vendors share short verified findings in near real time by piggybacking notes on tool results, with zero extra model calls, and the system broadcasts "stop" when the answer is already verified.
5. **Cache-aligned prompts for teams.** A prompt layout where all agents of the same model share one cached prefix, cutting input cost by up to about 70% for teams of five.

## 6. Decision gates (stop and rethink if a gate fails)

| Gate | When | Pass condition | If it fails |
|---|---|---|---|
| G1 | End of phase P6 (engine v1) | On the dev split, HIVE-Open beats the best single open model at equal cost on 3 of 5 verifiable families | Inspect logs by failure type (03 section 9), fix readout and team choice before building more features |
| G2 | End of phase P7 | Thought Bus ablation shows fewer tokens or higher accuracy on decomposable tasks | Keep the bus only for UI visibility; drop injection |
| G3 | End of phase P11 (learning loop) | Router plus VOC beats fixed policy on held-out clusters | Keep fixed policy tables |
| G4 | Before paper | T1 to T4 pass on frozen test sets with 95% confidence | Report honestly as a cost-efficiency paper |

## 7. Non-goals for version 4

- Training or fine-tuning our own large model. (Possible later: train a small router or orchestrator from our logs, like Kimi's PARL idea.)
- Running models on our own GPUs. We use OpenRouter first; self-hosting is a later cost option.
- Image or video generation as a core feature (allowed through MCP tools only).
