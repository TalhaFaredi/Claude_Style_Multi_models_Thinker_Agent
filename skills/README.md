# Thinker skill library

319 skills in 21 categories, in the open Agent Skills format (`SKILL.md` with YAML front matter). The engine loads them on demand (specs/09-skills-system.md), so the library does not cost tokens on every call.

| Path | Purpose |
|---|---|
| `library/<category>/<skill>/SKILL.md` | Generated skills. Do not edit by hand. |
| `_src/*.yaml` | The source catalog, one file per category. Edit these. |
| `_tools/build_skills.py` | Generates `library/`, `INDEX.md` and `index.json` from `_src/` (`--check` for CI). |
| `_tools/validate_skills.py` | Validates every SKILL.md (names, lengths, required sections, metadata). |
| `_tools/trigger_smoke_test.py` | Keyword-only test that each skill's example request finds the skill (top-3). |
| `INDEX.md` | Table of all skills with descriptions. |
| `index.json` | Metadata used by the retrieval indexer. |

Every skill body has the same sections: Purpose, Use when, Do not use when, Procedure, Output contract, Quality checks, Common mistakes, Tools. Category-level quality checks are added automatically (for example, every math skill requires a second-method check; every document skill requires a render check).

The 26 skills from v3 keep their names (for example `humanizer`, `writing-plans`, `pdf-report`, `fact-checking`, `web-page`, `png`).

Add a skill:

1. Add an entry to the right `_src/<nn>-<category>.yaml` (fields: `name`, `desc`, `triggers`, `ask`, `steps`, `output`, `checks`, optional `use`, `avoid`, `mistakes`, `tools`, `effort`, `tier`, `roles`). Quote any text that contains `: `.
2. `python _tools/build_skills.py && python _tools/validate_skills.py && python _tools/trigger_smoke_test.py`

Some skill designs were informed by public work: Anthropic's open skills repository (Apache-2.0) and obra/superpowers (MIT) for structure and the test-first approach to writing skills. All text here is original.
