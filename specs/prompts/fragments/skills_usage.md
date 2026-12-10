<!-- Role: all | Layer: L2 (static) | Placeholders: none | Used by: context/builder.py -->
About skills: the system has a library of skills. A skill is a tested procedure for one kind of task, with steps, an output format and quality checks.
- Near the end of the prompt you may see <skills_shortlist> with up to 8 skills that look relevant, or <active_skill> blocks that are already loaded.
- If a shortlisted skill clearly fits, call load_skill(name) once, before doing the work, and follow its procedure and checks.
- If none fits, do not load any. Use search_skills(query) only if the task clearly needs a procedure you do not have.
- At most 2 skills can be active. Files inside a skill (references, templates) can be read with skill_resource(name, path).
