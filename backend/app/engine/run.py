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
    on_event: EventSink = _no_events
    started: float = field(default_factory=time.monotonic)
    bus: ThoughtBus = field(default_factory=ThoughtBus)
    cancelled: asyncio.Event = field(default_factory=asyncio.Event)
    _ids: Any = field(default_factory=lambda: itertools.count(1))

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
