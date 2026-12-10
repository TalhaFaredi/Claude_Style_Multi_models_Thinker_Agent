# 21. Prior art: famous harnesses and what we take from each

You asked to study the most popular open agent harnesses and prompt collections and mix their best ideas. This file lists what was studied, what HIVE adopts, and what it deliberately does not copy.

Star counts change daily; the numbers below are from public counts published between August and October 2026 and are only a rough guide to popularity.

## 1. Coding and general agent harnesses

| Project | Popularity (approx.) | Pattern HIVE adopts | Where in specs |
|---|---|---|---|
| OpenCode (anomalyco/opencode) | about 165k to 193k stars | Provider-agnostic tool loop; read before edit; session sharing | 08 section 2 |
| OpenAI Codex CLI | about 104k to 129k stars | Sandboxed execution by default; approval modes per action class | 08 sections 3 and 4 |
| Google Gemini CLI | about 107k stars | Checkpointing long sessions; large-context file reading | 03 section 4.10 (fresh starts), 10 |
| OpenHands | about 83k to 91k stars | Sandboxed runtime per session; event-stream architecture; "code as action" for complex steps | 02, 07, strategy `pot` |
| Cline | about 70k stars | Human approval cards for risky actions; MCP connector catalog | 08 section 3, 16 section 8 |
| Aider | about 42k stars | Exact search-and-replace edits instead of rewriting whole files | `file_edit`, `artifact_update` patch mode |
| Goose (Block) | large | Extension-based tools through MCP | 08 section 5 |
| Claude Code (public docs) | very large | To-do list visible to the user; sub-agents with their own context; skills loaded on demand | 03 section 4.10, 09 |

## 2. Multi-agent and orchestration designs

| Source | What it showed | HIVE adoption |
|---|---|---|
| Cursor, "Scaling long-running autonomous coding" (Jan 2026) | Planners create tasks, workers finish them without coordinating, a judge decides to continue each cycle, periodic fresh starts fight drift | Planner, workers, cycle judge, handoff file (03 section 4.10) |
| Anthropic, multi-agent research system (2025) | Lead agent plus parallel subagents that compress findings; token usage explains most performance variance; multi-agent uses about 15x chat tokens | Workers return compact summaries; we spend tokens only where VOC is positive |
| Manus, context engineering (2025) | KV-cache hit rate is the key metric; stable prefix, append-only context, mask tools instead of removing them, file system as memory, a to-do file to keep goals in attention | 06 sections 2 and 7; `todo_write` |
| Kimi K2.5 Agent Swarm (Feb 2026) | Trained orchestrator (PARL) creates up to 100 sub-agents and up to 1,500 tool calls; up to 4.5x lower latency; "critical steps" metric | Parallel workers and critical-path planning (04 M11); training an orchestrator from our logs is future work |
| MetaGPT / AFlow, MaAS (ICML 2025) | Automated workflow search; query-dependent agent systems with early exit for easy queries | Tier policy and learned VOC gains (03 sections 4.2 and 4.7) |
| Avengers and Avengers-Pro (2025) | Embedding clusters plus per-cluster model scores route queries; reached a Pareto frontier vs single models | Cluster statistics and routing score (05) |
| LLMRouterBench (Jan 2026) | Many routers, including a commercial one, do not beat the best single model; big oracle gap from missing the one right model | Best-single baseline is mandatory; coverage-first team selection |
| Self-MoA (TMLR 2026), X-MAS (2025) | Mixing weak models hurts; heterogeneous teams help when models are chosen per function | Quality guard delta; vendor diversity only among strong arms |
| Debate or Vote (NeurIPS 2025), When Debate Helps (Oct 2026) | Voting explains most debate gains; debate helps only with a correct minority and verification-aware readout | Evidence-only cross-examination, max 2 rounds |
| Weaver (NeurIPS 2025) | Weighted combination of weak verifiers beats majority voting | Verifier fusion (04 M6) |
| DeepConf (ICLR 2026) | Confidence-aware early stopping saves many tokens at matched accuracy | Stop rule and confidence weighting (04 M7) |
| MAST (NeurIPS 2025) | 14 failure modes of multi-agent systems in 3 groups | Guards table (03 section 9) |
| Group Think (MediaTek 2025) | Concurrent reasoning threads that see each other's progress reduce redundancy | Thought Bus at tool boundaries (07) |
| OpenRouter Fusion router (2026) | A panel of models plus an analyst comparing answers, about 4x to 5x single-call cost | Included as a baseline in 19; HIVE differs by checking with execution and stopping early |

## 3. Frameworks and tools considered

| Project | Popularity (approx.) | Decision |
|---|---|---|
| Dify | about 150k stars | Not adopted: visual workflow builder is a different product; workflow ideas live in skills |
| browser-use | about 108k stars | Idea adopted as the `browser` tool (Playwright in the sandbox) |
| Mem0 | about 63k stars | Memory ideas already covered by the v3 memory design (facts with history) |
| AutoGen | about 60k stars | Not adopted: conversation-driven role-play agents add cost; HIVE uses strategy diversity and checks instead |
| CrewAI | about 56k stars | Same as AutoGen |
| LangGraph-style graphs | large | Not needed: the TaskGraph plus a small scheduler is simpler and fully under our control |

## 4. Skills and prompts

| Source | License | How it was used |
|---|---|---|
| Agent Skills open standard (agentskills.io) | Apache-2.0 (code), CC-BY-4.0 (docs) | Exact file format for all 319 skills; progressive disclosure |
| anthropics/skills | Apache-2.0 | Studied structure of production skills (documents, MCP builder, skill creator) |
| obra/superpowers | MIT | Test-first writing of skills; planning and verification skills ideas |
| x1xhlol/system-prompts-and-models-of-ai-tools and similar collections | GPL-3.0 repository of leaked vendor prompts | **Study only.** Patterns noted (role cards, tool-use rules, to-do discipline, data-versus-instruction separation), but no text copied: leaked prompts are other companies' work and copying them into a product or paper invites legal and ethical problems |

All prompts in `specs/prompts/` and all skills in `skills/` are original text written for this project.

## 5. Where HIVE is different from all of the above

1. One explicit value-of-computation rule decides routing, sampling, checking, debating and escalating.
2. Answers are chosen by executable evidence first, then calibrated weak judges, never by an averaging composer.
3. The team is chosen for coverage (who solves different questions) with a quality guard, per query cluster.
4. Agents of different vendors share short verified findings at tool boundaries, and verified answers stop redundant work.
5. Prompts are laid out so team members share cached prefixes, which makes teams much cheaper.
