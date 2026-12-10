# 12. Memory

Memory lets the assistant remember the user across chats and keep long chats coherent. v4 ports the v3 design (it passed 50/50 recall tests) to Postgres and adds project scoping.

## 1. Kinds of memory

| Kind | Scope | Written by | Read by | Table |
|---|---|---|---|---|
| User facts | user | memory writer after a turn (only durable facts, with source and date) | context builder (L3), `memory_search` | `memory_facts` |
| Project instructions | project | user | context builder (L3) | `projects.instructions` |
| Chat ledger | chat | ledger writer (goals, decisions, numbers, rules) | context builder (L3) | `chat_ledgers` |
| Chat summaries | chat | compaction (block summaries, checked) | context builder (L3 or L4 boundary) | `chat_summaries` |
| Archive | chat | all original messages, never deleted by compaction | `memory_search` with date filters | `messages` |

## 2. Rules (from v3, kept)

1. Facts are dated and keep history: a changed fact replaces the old one, which stays as history.
2. Never store passwords, keys, payment data, or health details as facts.
3. Temporary chats and "memory off" disable reads and writes.
4. The ledger writer runs only when the message contains goal, rule, number or preference signals (saves calls).
5. Compaction keeps every number, name, date and decision; a summary that loses one is redone (max 2 times).
6. Memory text is the user's own data: the model may quote it back; it is still treated as data, not instructions.

## 3. Changes in v4

1. Memory snapshot goes into layer L3 (cached), refreshed only when facts change, so it costs cache price per call.
2. Project scoping: chats inside a project share project instructions and project files.
3. `memory_search` tool uses hybrid retrieval (pgvector + full-text) over facts and archived messages with date filters ("what did I say last month about the budget?").
4. Users can view, edit and delete every fact in Settings > Memory; deletion is immediate and removes embeddings.
5. Export and import (v3 encrypted ZIP format) are kept.
