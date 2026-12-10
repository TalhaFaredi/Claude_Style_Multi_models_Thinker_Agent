# HIVE prompt library

These files are the source of every model instruction in v4. The coding agent copies this folder to `backend/app/prompts/hive/` (P3.1). Python never contains prompt text.

Format (same loader as v3): an HTML comment header, then the prompt. `$name` placeholders are filled by `prompts.render(name, **values)`; write `$$` for a literal dollar sign. The header lists role, layer (06 section 2) and placeholders; `tests/test_prompts.py` checks that the listed placeholders match the file.

| File | Role | Layer | Output |
|---|---|---|---|
| `core_system.md` | all | L0 | behavior rules |
| `fragments/skills_usage.md` | all | L2 | skills rules |
| `fragments/peer_notes_header.md` | agents | L5 | wrapper text for Thought Bus notes |
| `safety_screen.md` | intake | own call | JSON |
| `triage.md` | triage | own call | JSON |
| `proposer.md` + `strategies/*.md` + `contracts/*.md` | proposer | L5 + L6 | answer with contract |
| `verifier_program.md` | exec_math verifier | own call | Python code |
| `test_writer.md` | exec_code verifier | own call | pytest code |
| `judge_pairwise.md` | judge | own call | JSON |
| `judge_rubric.md` | judge | own call | JSON |
| `claim_check.md` | citations and grounding verifier | own call | JSON |
| `cross_examiner.md` | cross-exam | L5 + L6 | verdict contract |
| `referee.md` | referee | L5 + L6 | verdict contract |
| `synthesizer_patch.md` | synthesizer | own call | final text |
| `planner.md` | planner | L5 + L6 | TaskGraph JSON or patch JSON |
| `worker.md` | worker | L5 | tool loop, then TaskResult JSON |
| `task_check.md` | task judge | own call | JSON |
| `cycle_judge.md` | cycle judge | own call | JSON |
| `summarizer.md` | summarizer | own call | text |
| `answer_style.md` | final answer | L5 | style rules |

Writing rules (keep them when editing):

1. Short numbered instructions. Cheap models follow plain rules best.
2. Every prompt that sees outside text says it is data, not instructions.
3. JSON prompts end with the exact shape and "Return JSON only." Code also enforces `response_format` when the model supports structured outputs.
4. No dates, user names or other changing values in `core_system.md` (it is the cached prefix).
