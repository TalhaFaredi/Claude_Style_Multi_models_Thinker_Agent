"""Cache-aligned prompt layout (spec 06 section 2).

  L0 core system prompt   L1 tool schemas (sorted, stable JSON)   L2 skills header      -> one system message
  L3 session context (documents, memory, summaries; already built by app.memory)          -> system messages
  L4 conversation history (append-only)                                                    -> user/assistant turns
  L5 role card, strategy, contract, peer notes, coarse date   L6 the task or question      -> the final user turn

Different roles on the same model share L0..L4 byte for byte, so the provider caches the prefix once
(04 M2). Nothing that changes per call (date, role, notes) appears before L5.
"""
from __future__ import annotations

import datetime as _dt
import hashlib
import json
from dataclasses import dataclass, field

from app import prompts


def stable_json(obj) -> str:
    """Rule 3: deterministic serialization everywhere in prompts."""
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


@dataclass(frozen=True)
class SessionContext:
    """L3 and L4, computed once per run and shared by every agent."""
    session: tuple[str, ...] = ()            # L3 system blocks (documents, memory, summaries)
    history: tuple[tuple[str, str], ...] = ()  # L4 (role, content), oldest first


@dataclass(frozen=True)
class BuiltContext:
    messages: list[dict] = field(default_factory=list)
    prefix_hash: str = ""


def l0_l2(tools: list[dict] | None = None, with_skills_header: bool = False) -> str:
    parts = [prompts.render("hive/core_system")]
    if tools:
        names = sorted(t["function"]["name"] for t in tools)
        parts.append("<tools_available>" + stable_json(names) + "</tools_available>")
    if with_skills_header:
        parts.append(prompts.render("hive/fragments/skills_usage"))
    return "\n\n".join(parts)


def build(session: SessionContext, *, role_card: str, task: str, tools: list[dict] | None = None, peer_notes: str = "",
          date: _dt.date | None = None, with_skills_header: bool = False, extra_turns: list[dict] | None = None) -> BuiltContext:
    """Messages for one call. extra_turns: this agent's own earlier turns (tool loop), appended after L6."""
    system = l0_l2(tools, with_skills_header)
    msgs: list[dict] = [{"role": "system", "content": system}]
    msgs += [{"role": "system", "content": block} for block in session.session]
    msgs += [{"role": role, "content": content} for role, content in session.history]
    prefix_hash = hashlib.sha256(stable_json(msgs).encode()).hexdigest()[:16]
    day = (date or _dt.date.today()).isoformat()
    tail = [role_card.strip()]
    if peer_notes:
        tail.append(peer_notes.strip())
    tail.append(f"Today's date: {day}.")
    tail.append(task.strip())
    msgs.append({"role": "user", "content": "\n\n".join(tail)})
    msgs += extra_turns or []
    return BuiltContext(msgs, prefix_hash)


def from_app_messages(messages: list[dict]) -> SessionContext:
    """Adapt app.memory.build() output: drop its v3 rules message and the final user turn, keep L3 and L4."""
    session, history = [], []
    body = messages[1:-1] if messages and messages[0].get("role") == "system" else messages[:-1]
    for m in body:
        content = m.get("content")
        if not isinstance(content, str):
            continue
        if m["role"] == "system" and not history:
            session.append(content)
        elif m["role"] in ("user", "assistant"):
            history.append((m["role"], content))
    return SessionContext(tuple(session), tuple(history))
