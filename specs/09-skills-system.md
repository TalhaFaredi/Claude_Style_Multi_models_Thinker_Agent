# 09. Skills system (319 skills)

A skill is a folder with a `SKILL.md` file that teaches the agent how to do one kind of task well, step by step, with a quality checklist. Skills are loaded only when needed, so 319 skills do not cost tokens on every call.

## 1. Format (Agent Skills open standard + our metadata)

We follow the open Agent Skills specification (agentskills.io): YAML front matter with required `name` (1 to 64 chars, lowercase letters, digits, single hyphens, equal to the folder name) and `description` (1 to 1,024 chars, says what it does and when to use it). Optional `license`, `compatibility`, `metadata` (string to string map) and `allowed-tools` (space-separated, experimental). Body under 500 lines; extra material in `references/`, `scripts/`, `assets/`.

Our metadata keys (all values are strings, as the standard requires):

| Key | Example | Used by |
|---|---|---|
| `category` | `math` | index, UI filters |
| `version` | `1.0` | cache keys |
| `effort` | `low`, `medium`, `high` | reasoning budget hint (04 M10) |
| `tier-hint` | `T2` | minimum tier when this skill is active |
| `tools` | `code_exec web_search` | tool allow-list hint |
| `roles` | `proposer worker` | which roles may load it |
| `triggers` | `integral, derivative, limit` | keyword boost in retrieval |
| `ask` | `What is the integral of x e^x?` | example user request; used for retrieval tests |

Example:

```markdown
---
name: calculus
description: Solves and explains derivatives, integrals, limits and series with symbolic checks. Use for any calculus question, homework or proof step involving rates of change or areas.
license: Apache-2.0
metadata:
  category: math
  version: "1.0"
  effort: medium
  tier-hint: T2
  tools: code_exec
  roles: proposer worker
  triggers: derivative, integral, limit, series, differentiate, integrate
  ask: "Find the integral of x*e^x from 0 to 1 and explain each step."
---
# Calculus
...
```

## 2. Body structure (every generated skill follows it)

1. **Purpose** (one line).
2. **Use when / Do not use when** (sharp boundaries, so the selector does not misfire).
3. **Procedure** (numbered, concrete steps; includes where to verify).
4. **Output contract** (exact shape of the result).
5. **Quality checks** (what to verify before finishing; maps to verifiers).
6. **Common mistakes** (what agents usually get wrong).
7. **Tools** (which tools help and how).

## 3. Library layout

```text
skills/
  INDEX.md                     generated table of all skills
  index.json                   generated metadata for the indexer
  _src/*.yaml                  source catalog (one file per category); edit these, then run the build
  _tools/build_skills.py       generates SKILL.md files, INDEX.md, index.json
  _tools/validate_skills.py    checks names, lengths, folder names, duplicates, required sections
  library/<category>/<skill-name>/SKILL.md
```

21 categories, 319 skills (full list in `skills/INDEX.md`):

| Category | Count | Examples |
|---|---|---|
| reasoning | 16 | problem-decomposition, first-principles, counterexample-search, fermi-estimation |
| math | 16 | calculus, probability, olympiad-strategies, symbolic-verification |
| science | 15 | physics-problem-solving, dimensional-analysis, paper-reading |
| coding | 16 | systematic-debugging, test-driven-development, code-review |
| stacks | 16 | python-expert, nextjs-app-router, fastapi-backend, sql-postgres |
| engineering | 16 | system-design, threat-modeling, spec-writing, database-schema-design |
| data | 16 | exploratory-data-analysis, ab-test-analysis, time-series-forecasting |
| ml | 16 | rag-design, llm-eval-harness, prompt-engineering, agent-design |
| documents | 16 | pdf-report, docx-document, pptx-presentation, xlsx-spreadsheet |
| design | 16 | ui-mockup, design-tokens, diagram-mermaid, data-chart-design |
| writing | 16 | clear-writing, editing-proofreading, technical-writing, humanizer |
| research | 15 | deep-research-report, source-evaluation, fact-checking |
| business | 16 | product-requirements-doc, okr-planning, go-to-market |
| finance-legal | 15 | financial-statement-analysis, loan-amortization, contract-review-checklist |
| education | 15 | lesson-plan, quiz-generation, step-by-step-tutor |
| communication | 15 | email-writing, meeting-notes, feedback-delivery |
| agent-ops | 16 | writing-plans, verification-before-completion, subagent-delegation |
| files | 16 | pdf-extraction, table-extraction, spreadsheet-formulas, file-conversion |
| integrations | 15 | mcp-builder, github-workflows, webhook-design, oauth-setup |
| productivity | 15 | task-prioritization, travel-itinerary, brainstorming |
| care | 6 | health-info-general, mental-health-support, crisis-response |

The 26 v3 skills are migrated with their names (for example `humanizer`, `writing-plans`, `pdf-report`, `fact-checking`) so old chats and tests still resolve.

## 4. Indexing (`skills/index.py`)

At deploy (and when a skill changes):

1. Parse and validate every `SKILL.md` (`validate_skills.py` rules).
2. Build the retrieval text: `name + description + triggers + ask`.
3. Embed it (embedding cache) and store in `skill_index` (pgvector) with a BM25 field (Postgres full-text `tsvector`).
4. Store the body token count and file hash.

## 5. Selection at run time (`skills/retrieve.py`)

```python
def shortlist(query: str, triage: TriageResult, role: str, k: int = 8) -> list[SkillCard]:
    dense = vector_search(embed(query), top=30)                     # cosine
    sparse = bm25_search(query, top=30)                              # keywords and triggers
    fused = rrf(dense, sparse, k=60)                                 # reciprocal rank fusion
    fused = [s for s in fused if role in s.roles]
    fused = boost(fused, category=domain_to_categories(triage.domain), factor=1.15)
    fused = boost(fused, output_kind=triage.output_kind)            # e.g. pptx -> pptx-presentation
    return fused[:k]
```

Then:

1. The shortlist (name + one-line description, about 25 tokens each, about 200 tokens total) goes into layer L5 of the prompt (06 section 2), so the cached prefix is not affected.
2. If the top skill's fused score is above `preload_threshold` (0.75) and clearly ahead of the second (margin 0.1), the engine **preloads** its body into L5 (saves one tool turn).
3. Otherwise the model decides: it calls `load_skill(name)` if a skill fits. The system prompt tells it to do so before starting (prompts/hive/fragments/skills_usage.md).
4. At most 2 active skills per agent; total skill body budget 4,000 tokens per call; if a third is needed, the agent must unload one (`load_skill` returns a warning).
5. Skill `tools` metadata adds those tools to the run's allow-list only if the user's permissions allow them.
6. Skill `tier-hint` raises the tier floor (for example `olympiad-strategies` sets T3) unless the user chose Fast.

## 6. Making sure agents really use skills well

1. **Trigger evaluation** (CI job `skills_trigger_eval`): a frozen file `skills/_eval/queries.jsonl` holds 2 held-out paraphrased requests per skill (written once by a model from a different family than the retriever's embedder, spot-checked by a person) plus 50 near-miss queries. Targets with the production hybrid retriever: top-3 recall >= 95%, top-1 false trigger <= 5%. The `ask` field is only a smoke test, because the build tuned triggers against it.
   - Baseline measured at build time (2026-12-10) with `skills/_tools/trigger_smoke_test.py` (BM25 only, no embeddings, `ask` examples): **top-1 75.5%, top-3 94.0%** over 319 skills. Dense plus BM25 fusion is expected to raise this; the 19 remaining misses are listed by the script and are the first candidates for description rewrites.
2. **Outcome evaluation** (monthly): for 40 skills with measurable outputs (math, code, documents), run A/B: with skill vs. without, same models. Keep skills that do not hurt; rewrite those that do.
3. **Usage logs:** `skill_usage` table records shortlist position, loaded or not, preloaded or not, run outcome. Skills that are never loaded when shortlisted get their description rewritten.

## 7. User and project skills

Users can upload skills (zip with a SKILL.md). Rules: validated, stored per user or project, treated as **untrusted**: their scripts run only in the sandbox, their text is shown to the model as skill instructions but cannot override core safety rules, and they cannot add tools the user has not enabled. Org admins can publish skills to the whole organization.

## 8. Build commands

```bash
python skills/_tools/build_skills.py      # writes library/, INDEX.md, index.json from _src/*.yaml
python skills/_tools/validate_skills.py   # exits non-zero on any error
```
