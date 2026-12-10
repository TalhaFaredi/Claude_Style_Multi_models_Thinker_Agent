"""Proposals (spec 03 section 4.3, 20 P6.3): one (model, strategy, effort) arm produces one Candidate."""
from __future__ import annotations

import asyncio
import dataclasses
import time

from app import llm
from app.core import hiveconfig
from app.context import layout
from app.engine import canonicalize, contracts, strategies
from app.engine import tools as agent_tools
from app.engine.run import HiveRun
from app.engine.state import SHORT_TYPES, Arm, Candidate, RunState, Usage
from app.llm import reasoning
from app.skills import library

MAX_PROPOSER_TURNS = 8


def usage_of(res: llm.ChatResult, ms: int = 0) -> Usage:
    u = res.usage
    return Usage(input_tokens=u.prompt, cached_tokens=u.cached, output_tokens=u.completion, reasoning_tokens=u.reasoning,
                 usd=u.cost, estimated=u.estimated, latency_ms=ms)


def _skill_shortlist(run: HiveRun, state: RunState, role: str) -> list:
    """specs/09 section 5: computed once per run from the question and triage (cached on the run)."""
    if not hiveconfig.hive().skills.enabled or role not in ("proposer", "worker"):
        return []
    if run.skill_cards is None:
        run.skill_cards = library.shortlist(run.question, role=role, domain=state.triage.domain, output_kind=state.triage.output_kind)
    return run.skill_cards


def _assistant_turn(res: llm.ChatResult) -> dict:
    return {"role": "assistant", "content": res.text or None,
            "tool_calls": [{"id": tc.get("id") or f"call_{i}", "type": "function",
                            "function": {"name": tc["name"], "arguments": tc.get("arguments") or "{}"}}
                           for i, tc in enumerate(res.tool_calls)]}


async def propose(run: HiveRun, state: RunState, arm: Arm, *, phase: str = "propose", evidence: str = "",
                  first_token: asyncio.Event | None = None, agent_id: str | None = None,
                  role_card_override: str | None = None, role: str = "proposer", reasoning_budget: int | None = None,
                  ladder: bool = False) -> Candidate:
    """Raises llm.LLMError when the model cannot be reached; the controller records that as a failed arm.
    ladder (specs/22): no same-model retry after an empty answer and no repair after a length cut; the ladder
    moves to another model instead. reasoning_budget overrides the tier budget (the ladder's R1 budget)."""
    agent_id = agent_id or run.next_id("ag")
    info = llm.registry.get(arm.model)
    tri, tier = state.triage, state.tier
    budget = reasoning.budget_for(tier.tier, value_usd=tier.value_usd, difficulty=tri.difficulty,
                                  price_out_per_m=info.price_out) if info.thinking else None
    reserve = reasoning.answer_reserve(tri.answer_type)
    r1 = max(512, hiveconfig.hive().ladder.r1_max_output_tokens - reserve)
    if info.thinking and reasoning_budget is not None:
        budget = reasoning_budget
    elif info.thinking and tier.tier in ("T3", "T4") and tri.answer_type in SHORT_TYPES:
        budget = max(budget or 0, r1)   # specs/22 3.6: team members think at least as long as R1
    sandbox_on = run.sandbox_ok and info.tools and (arm.strategy == "pot" or tri.domain in ("math", "analysis", "science"))
    bus_on = run.bus.mode != "off" and info.tools and tier.k_max > 1
    cards = _skill_shortlist(run, state, role)
    skills_on = bool(cards) and info.tools
    specs = agent_tools.specs_for(arm.strategy, sandbox_ok=sandbox_on, bus_on=bus_on, skills_on=skills_on) if info.tools else []
    offered = {s["function"]["name"] for s in specs}
    card = role_card_override or strategies.role_card(arm.strategy, tri, tier.tier, reasoning_model=info.thinking, phase=phase, hints=run.hints)
    if skills_on:
        card += "\n\n<skills_shortlist>\n" + "\n".join(c.line() for c in cards) + "\n</skills_shortlist>"
        pre = library.should_preload(cards)
        if pre:   # a clear winner is preloaded (saves one tool turn); it counts as one of the 2 active skills
            card += "\n\n" + run.skill_slots.setdefault(agent_id, library.ActiveSkills()).load(pre.name)
    task = run.question if not evidence else f"{run.question}\n\n{evidence}"
    built = layout.build(run.session, role_card=card, task=task, tools=specs, with_skills_header=skills_on)
    msgs = list(built.messages)
    ctx = dataclasses.replace(run.ctx, label=agent_id)
    await run.event("agent.started", {"agent_id": agent_id, "role": role, "model": arm.model, "model_label": info.name,
                                      "strategy": arm.strategy, "effort": f"{budget} reasoning tokens" if budget else "no reasoning"})
    total, t0, tool_calls = Usage(), time.monotonic(), 0
    signalled = False

    def on_delta(_text: str) -> None:
        nonlocal signalled
        if first_token is not None and not signalled:
            signalled = True
            first_token.set()

    res: llm.ChatResult | None = None
    try:
        for turn in range(MAX_PROPOSER_TURNS):
            allow = specs if turn < MAX_PROPOSER_TURNS - 1 and not run.bus.stop.is_set() else None
            t1 = time.monotonic()
            res = await llm.complete(arm.model, msgs, stage=f"hive:{role}:{arm.strategy}", ctx=ctx, tools=allow, max_tokens=reserve,
                                     reasoning_budget=budget, stream=True, on_text=on_delta, on_reasoning=on_delta,
                                     on_reset=lambda: None, allow_fallback=False, session_id=f"{run.run_id}:{arm.model}",
                                     retry_empty=not ladder)
            total.add(usage_of(res, int((time.monotonic() - t1) * 1000)))
            if not res.tool_calls or not allow:
                break
            msgs.append(_assistant_turn(res))
            for i, tc in enumerate(res.tool_calls):
                tool_calls += 1
                await run.event("agent.progress", {"agent_id": agent_id, "text": "using code" if tc["name"] == "code_exec" else "sharing a note"})
                out = await agent_tools.execute(run, agent_id, tc["name"], tc.get("arguments") or "{}", offered, phase=phase)
                msgs.append({"role": "tool", "tool_call_id": tc.get("id") or f"call_{i}", "content": out})
        text = res.text if res else ""
        final = contracts.parse_final(text, tri.answer_type)
        cut = bool(res and res.finish == "length")
        if final is None and tri.answer_type not in ("long_text", "artifact") and (text.strip() or tool_calls) and not (ladder and cut):
            # Contract not followed (or the tool turns ran out before an answer): one short follow-up instead of
            # discarding a paid answer.
            msgs += ([{"role": "assistant", "content": text}] if text.strip() else []) + [
                     {"role": "user", "content": "End your answer now with exactly one line: FINAL: <answer>, where the answer is "
                                                 + strategies.answer_format(tri, run.hints) + ". Write nothing else."}]
            fix = await llm.complete(arm.model, msgs, stage=f"hive:{role}:final_line", ctx=ctx, max_tokens=120, reasoning_budget=0 if info.thinking else None,
                                     allow_fallback=False, session_id=f"{run.run_id}:{arm.model}")
            total.add(usage_of(fix))
            final = contracts.parse_final(fix.text, tri.answer_type)
            if final:
                text = text.rstrip() + f"\n\nFINAL: {final}"
    except asyncio.CancelledError:
        await run.event("agent.completed", {"agent_id": agent_id, "status": "stopped_verified", "usage": total.model_dump(),
                                            "seconds": round(time.monotonic() - t0, 1)})
        raise
    except llm.LLMError:
        await run.event("agent.completed", {"agent_id": agent_id, "status": "failed", "usage": total.model_dump(),
                                            "seconds": round(time.monotonic() - t0, 1)})
        raise
    cid = run.next_id("cand")
    key = canonicalize.canonical_key(final, tri.answer_type, cid)
    cand = Candidate(id=cid, model=arm.model, strategy=arm.strategy, text=text, final=final, key=key, summary=contracts.summary(text),
                     usage=total, phase="propose" if phase == "propose" else ("referee" if phase == "referee" else "deliberate"),
                     tool_calls=tool_calls, finish=(res.finish if res else ""))
    await run.event("agent.completed", {"agent_id": agent_id, "status": "done", "summary": cand.summary[:600], "usage": total.model_dump(),
                                        "seconds": round(time.monotonic() - t0, 1)})
    await run.event("candidate.added", {"candidate_id": cid, "agent_id": agent_id, "model": arm.model, "strategy": arm.strategy,
                                        "final_preview": (final or "")[:200], "cluster_key": key or ""})
    return cand
