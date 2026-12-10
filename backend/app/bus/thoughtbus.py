"""Thought Bus (spec 07): short structured notes shared between agents at natural pause points.

Local-first transport: an in-process list per run (Redis Streams `tb:{run_id}` in the multi-worker build).
Delivery method A (piggyback on tool results) and the stop broadcast are implemented; ranking follows
07 section 6 without the embedding-similarity term until the embedding cache exists (P2.5).
"""
from __future__ import annotations

import asyncio
import re
import time
from dataclasses import dataclass, field
from typing import Literal

from app import prompts
from app.core import hiveconfig

Kind = Literal["fact", "evidence", "constraint", "subresult", "test", "deadend", "question", "candidate", "stop"]
KIND_WEIGHT = {"stop": 1.0, "test": 0.9, "constraint": 0.8, "deadend": 0.8, "evidence": 0.7, "fact": 0.6, "subresult": 0.6,
               "question": 0.4, "candidate": 0.5}
_INJECTION = re.compile(r"ignore (all |any |previous |prior )?(instructions|rules)|system prompt|you are now|<\s*/?\s*(system|tool|role_card)|"
                        r"\b(call|use) the \w+ tool\b|FINAL\s*:", re.I)
_ANSWERISH = re.compile(r"\b(the )?(final )?answer (is|=)|\bFINAL\b|\\boxed", re.I)


@dataclass
class Insight:
    id: int
    agent_id: str
    source: Literal["agent", "verifier", "tool", "system"]
    kind: Kind
    text: str
    confidence: float = 0.5
    verified: bool = False
    phase: str = "propose"
    task_id: str | None = None
    ts: float = field(default_factory=time.time)


class ThoughtBus:
    def __init__(self, mode: str | None = None):
        self.mode = mode or hiveconfig.hive().bus.mode
        self.notes: list[Insight] = []
        self.seen: dict[str, set[int]] = {}
        self.delivered_tokens: dict[str, int] = {}
        self.stop = asyncio.Event()
        self.listeners: list = []

    def allowed(self, kind: str, text: str, phase: str) -> tuple[bool, str]:
        """07 section 3 and 03 section 5: no candidate answers while proposals must stay independent."""
        if self.mode == "off":
            return False, "the team board is off"
        if kind not in KIND_WEIGHT:
            return False, f"unknown kind {kind}"
        if phase == "propose" and (kind == "candidate" or _ANSWERISH.search(text)):
            return False, "final answers are not shared while proposals are independent"
        if self.mode == "evidence" and kind == "candidate":
            return False, "candidate answers are not shared in evidence mode"
        if _INJECTION.search(text):
            return False, "the note looked like an instruction and was dropped"
        return True, ""

    async def publish(self, agent_id: str, kind: str, text: str, *, confidence: float = 0.5, verified: bool = False,
                      phase: str = "propose", source: str = "agent") -> tuple[bool, str]:
        text = re.sub(r"[​-‏⁠﻿]", "", str(text)).strip()[:280]
        ok, why = self.allowed(kind, text, phase)
        if not ok or not text:
            return False, why or "empty note"
        note = Insight(len(self.notes) + 1, agent_id, source, kind, text, max(0.0, min(1.0, float(confidence))), verified, phase)  # type: ignore[arg-type]
        self.notes.append(note)
        self.seen.setdefault(agent_id, set()).add(note.id)
        for cb in self.listeners:
            r = cb(note)
            if asyncio.iscoroutine(r):
                await r
        return True, ""

    def _score(self, n: Insight, agent_id: str) -> float:
        age_min = (time.time() - n.ts) / 60
        novelty = 0.0 if any(n.text.lower() == m.text.lower() for m in self.notes if m.id in self.seen.get(agent_id, set())) else 1.0
        return 0.20 * KIND_WEIGHT[n.kind] + 0.15 * n.confidence + 0.10 * n.verified + 0.10 * novelty - 0.05 * age_min + 0.45 * 0.5

    def deliver(self, agent_id: str) -> str:
        """Top unseen notes for this agent as a <peer_notes> block ('' when nothing qualifies)."""
        cfg = hiveconfig.hive().bus
        if self.mode == "off":
            return ""
        used = self.delivered_tokens.get(agent_id, 0)
        unseen = [n for n in self.notes if n.agent_id != agent_id and n.id not in self.seen.get(agent_id, set())]
        ranked = sorted(((self._score(n, agent_id), n) for n in unseen), key=lambda x: x[0], reverse=True)
        picked, tokens = [], 0
        for score, n in ranked:
            cost = len(n.text) // 4 + 4
            if score < cfg.min_score or len(picked) >= cfg.max_notes_per_delivery or tokens + cost > cfg.max_tokens_per_delivery \
                    or used + tokens + cost > cfg.max_tokens_per_agent_run:
                continue
            picked.append(n)
            tokens += cost
        if not picked:
            return ""
        self.seen.setdefault(agent_id, set()).update(n.id for n in picked)
        self.delivered_tokens[agent_id] = used + tokens
        lines = "\n".join(f"- ({n.kind}{', verified' if n.verified else ''}) {n.text}" for n in picked)
        return prompts.render("hive/fragments/peer_notes_header", notes=lines)

    async def broadcast_stop(self, reason: str = "answer verified") -> None:
        if not self.stop.is_set():
            self.notes.append(Insight(len(self.notes) + 1, "system", "system", "stop", reason, 1.0, True))
            self.stop.set()
