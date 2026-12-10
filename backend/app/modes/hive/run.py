"""HIVE inside the chat app: runs the engine for a Thinker request and shows it with the existing UI events.

Spec v4 events (run.triage, candidate.added, readout.decision ...) are kept on the message (view.meta.hive) for
transparency; the live screen gets the event types the current frontend already renders:
status lines, the triage/tier notes, one lane per agent, and the readout as the composer card.

UI mapping of the old Thinker settings: style "together" -> Deep (cross-examination + referee), otherwise Think.
Mixed-team models the user picked are respected as the proposer pool; otherwise HIVE picks its open-weight pool.
"""
from __future__ import annotations

from app import llm, memory
from app.context.layout import from_app_messages
from app.core.config import env
from app.engine import controller
from app.engine.run import HiveRun
from app.modes.common import Result, emit_buffered
from app.pipeline.runtime import RunContext

STRATEGY_LABEL = {"direct": "Direct", "plan_solve": "Plan, then solve", "pot": "Writes a program", "backward": "Works backwards",
                  "skeptic": "Looks for traps", "retrieve_first": "Evidence first", "analogy": "By analogy"}
ROLE_LABEL = {"cross_examiner": "Re-checks the disagreement", "referee": "Referee"}
HIVE_POOL = env("HIVE_POOL", default="open")          # open (HIVE-Open) | max (frontier referee allowed)


class _Lanes:
    def __init__(self, rc: RunContext):
        self.rc = rc
        self.agents: dict[str, dict] = {}
        self.log: list[dict] = []

    async def push(self, round_text: str) -> None:
        await self.rc.emit({"type": "agents", "roundText": round_text, "agents": list(self.agents.values())})

    async def __call__(self, type_: str, data: dict) -> None:
        self.log.append({"type": type_, "data": data})
        self.rc.view.setdefault("meta", {})["hive"] = self.log[-200:]
        if type_ == "run.triage":
            await self.rc.emit({"type": "thinking", "notes": [data["label"]]})
        elif type_ == "run.tier_selected":
            names = ", ".join(f"{llm.registry.get(t['model']).name} ({STRATEGY_LABEL.get(t['strategy'], t['strategy'])})"
                              for t in data.get("team", [])[:5] if t["model"] in llm.registry.models)
            await self.rc.status(f"{data['tier']}: {data['reason']}")
            if names:
                await self.rc.emit({"type": "thinking", "notes": [self.log[0]["data"]["label"] if self.log else "", f"Team: {names}"]})
        elif type_ == "agent.started":
            label = ROLE_LABEL.get(data["role"]) or STRATEGY_LABEL.get(data.get("strategy", ""), data.get("strategy", ""))
            self.agents[data["agent_id"]] = {"role": label, "model": data.get("model_label") or data["model"], "status": "thinking"}
            await self.push("Models are working independently")
        elif type_ == "agent.progress" and data["agent_id"] in self.agents:
            self.agents[data["agent_id"]]["status"] = "revising"
            await self.push(data["text"].capitalize())
        elif type_ == "agent.completed" and data["agent_id"] in self.agents:
            self.agents[data["agent_id"]]["status"] = "ready"
            status = {"done": "answered", "failed": "failed", "stopped_verified": "stopped (already verified)", "cancelled": "stopped"}
            await self.push(f"{self.agents[data['agent_id']]['model']} {status.get(data['status'], data['status'])}")
        elif type_ == "readout.update" and data.get("clusters"):
            groups = "; ".join(f"{c['preview'] or '?'}: {round(c['p'] * 100)}% ({c['members']})" for c in data["clusters"][:3])
            await self.rc.emit({"type": "composer", "model": "Readout", "status": "running", "explanation": f"Answer groups: {groups}"})
        elif type_ == "readout.decision":
            await self.rc.emit({"type": "composer", "model": "Readout", "status": "done", "explanation": data["explanation"]})
        elif type_ == "status.line":
            await self.rc.status(data["text"])


def _pinned(team: dict) -> list[str] | None:
    if team.get("source") != "mixed":
        return None
    ids = [m for m in dict.fromkeys(team.get("mixed") or []) if m in llm.registry.models]
    return ids or None


async def run_hive(rc: RunContext, text: str) -> Result:
    team = rc.req.get("team") or {}
    mode = (rc.req.get("hive") or {}).get("mode") or ("deep" if team.get("style") == "together" else "think")
    size_model = rc.req["simple"]["model"] if rc.req["simple"]["model"] in llm.registry.models else next(iter(llm.registry.models))
    built = await memory.build(rc.chat_id, text, size_model, ctx=rc.ctx)
    rc.evidence = built.files.text if built.files else ""
    lanes = _Lanes(rc)
    await rc.status("Looking at the question")
    run = HiveRun(run_id=rc.run_id, question=text, ctx=rc.ctx, session=from_app_messages(built.messages), mode=mode,
                  open_only=HIVE_POOL != "max", allow_frontier_referee=HIVE_POOL == "max", pinned=_pinned(team),
                  has_files=bool(built.files and built.files.mode != "none"), time_limit_s=max(30.0, rc.remaining_time() - 15),
                  on_event=lanes)
    try:
        out = await controller.solve(run)
    except controller.NoModels as e:
        return Result(str(e), warning="HIVE could not start.", partial=True)
    ans = out.answer
    text_out = ans.text
    if ans.low_confidence:
        text_out += "\n\n_Note: the models did not reach a confident, checked answer; treat this result with care._"
    await emit_buffered(rc, text_out)
    warning = None
    if out.state.stop_reason in ("budget", "time"):
        warning = f"HIVE stopped at the {out.state.stop_reason} limit and gave its best answer so far."
    rc.view.setdefault("meta", {})["hiveSummary"] = {"tier": ans.tier, "p": round(ans.p, 4), "stop": out.state.stop_reason,
                                                     "candidates": len(out.state.candidates), "explanation": ans.explanation}
    return Result(text_out, [], warning, ans.model or "", extra=out.state)
