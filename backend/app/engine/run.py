"""One HIVE run: question, shared session context, budget meter, event sink, Thought Bus, stop signal."""
from __future__ import annotations

import asyncio
import itertools
import time
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable

from app import llm
from app.bus import ThoughtBus
from app.context.layout import SessionContext

EventSink = Callable[[str, dict], Awaitable[None]]


async def _no_events(_type: str, _data: dict) -> None:
    return None


@dataclass
class HiveRun:
    run_id: str
    question: str
    ctx: llm.CallContext
    session: SessionContext = field(default_factory=SessionContext)
    mode: str = "auto"                    # auto | fast | think | deep
    open_only: bool = True                # HIVE-Open: open-weight proposers only
    allow_frontier_referee: bool = False  # HIVE-Max
    pinned: list[str] | None = None       # user-chosen proposer models
    hints: dict = field(default_factory=dict)
    has_files: bool = False
    time_limit_s: float = 420.0
    sandbox_ok: bool = True
    ladder: bool = True                   # specs/22: short answers go up the cascade first (False = the v4 crowd)
    on_event: EventSink = _no_events
    started: float = field(default_factory=time.monotonic)
    bus: ThoughtBus = field(default_factory=ThoughtBus)
    cancelled: asyncio.Event = field(default_factory=asyncio.Event)
    failed_models: set[str] = field(default_factory=set)      # returned no answer this run: never called again (specs/22 3.4)
    inflight: dict[str, float] = field(default_factory=dict)  # expected cost of launched, unfinished steps
    skill_cards: list | None = None                           # shortlist, computed once per run (specs/09)
    skill_slots: dict = field(default_factory=dict)           # agent_id -> ActiveSkills
    _ids: Any = field(default_factory=lambda: itertools.count(1))

    def reserve(self, key: str, amount: float, cap: float) -> bool:
        """Book a step's expected cost before launch; refuse when spent + in flight + this would pass the cap."""
        if self.spent() + sum(self.inflight.values()) + max(0.0, amount) > cap + 1e-12:
            return False
        self.inflight[key] = max(0.0, amount)
        return True

    def release(self, key: str) -> None:
        self.inflight.pop(key, None)

    def next_id(self, prefix: str) -> str:
        return f"{prefix}_{next(self._ids)}"

    def spent(self) -> float:
        return self.ctx.meter.usd if self.ctx.meter else 0.0

    def remaining_budget(self) -> float:
        return self.ctx.meter.remaining if self.ctx.meter else float("inf")

    def elapsed(self) -> float:
        return time.monotonic() - self.started

    def time_left(self) -> float:
        return self.time_limit_s - self.elapsed()

    async def event(self, type_: str, data: dict) -> None:
        try:
            await self.on_event(type_, data)
        except Exception:   # the UI must never break the engine
            pass
