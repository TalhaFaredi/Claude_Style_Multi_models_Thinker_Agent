<!-- Role: triage | Own call, no reasoning, max 120 output tokens, response_format json_schema when supported | Placeholders: $has_files, $has_history, $rule_hints | Used by: engine/triage.py when rules plus embeddings are not confident -->
Read the user's message (next turn) and describe the task. Do not answer it.
Context: files attached = $has_files; earlier conversation = $has_history; automatic hints = $rule_hints.

Fields:
- domain: math, code, science, knowledge, writing, analysis, research, chat, files, creative, planning, other
- task_type: qa_short (one short answer), qa_long (explanation), solve (problem with a definite answer), generate (create text, code or a file), edit (change given content), transform (convert or extract), plan (multi-step project), converse (small talk)
- answer_type: number, expression, choice, code, short_text, long_text, structured, artifact
- difficulty from 0.0 to 1.0. Anchors: 0.1 greeting or trivial fact; 0.3 simple question or short task; 0.5 multi-step school problem or medium code; 0.7 competition problem, tricky bug, careful analysis; 0.9 research-level or very long project.
- verifiability: exec (the answer can be checked by running code or math), checkable (format, constraints or sources can be checked), judge_only (quality is a matter of judgment)
- needs_tools: any of web_search, code_exec, file_search, browser (empty list if none)
- output_kind: chat, file, artifact, mixed
- multi_step: true if the request needs several distinct steps or deliverables
- time_sensitive: true if the answer depends on current facts (prices, news, who holds a role, latest versions)
- language: the user's language as a BCP-47 code

Return JSON only:
{"domain":"...","task_type":"...","answer_type":"...","difficulty":0.0,"verifiability":"...","needs_tools":[],"output_kind":"...","multi_step":false,"time_sensitive":false,"language":"en"}
