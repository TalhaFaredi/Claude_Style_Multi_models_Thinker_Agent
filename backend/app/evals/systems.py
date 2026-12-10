"""Systems compared on a suite (spec 19 section 3). Every system gets the same answer-format instruction.

single:<model>   one call, the shared instruction template, a matched reasoning budget
hive-open        HIVE with open-weight models only (proposers, checkers, judges, referee)
hive-max         HIVE plus an optional frontier referee
"""
from __future__ import annotations

import re
import time
from dataclasses import dataclass, field

from app import llm
from app.context.layout import SessionContext
from app.engine import contracts
from app.engine.controller import solve
from app.engine.run import HiveRun
from app.evals.datasets import Item

FORMAT = {"number": "an integer or exact number, with no units or words",
          "expression": "an exact simplified expression (fractions, roots and pi allowed), in LaTeX or plain text"}
TEMPLATE = "{problem}\n\nSolve the problem. Check your work. End with exactly one final line:\nFINAL: <answer>\nwhere <answer> is {fmt}."


@dataclass
class SystemResult:
    final: str | None
    usd: float
    seconds: float
    calls: int
    tokens_out: int
    estimated: bool = False
    detail: dict = field(default_factory=dict)


def _fallback_final(text: str) -> str | None:
    found = contracts.parse_final(text, "number")
    if found:
        return found
    nums = re.findall(r"-?\d+(?:/\d+)?", text[-400:])
    return nums[-1] if nums else None


async def run_single(model: str, item: Item, meter, *, reasoning_budget: int = 8000) -> SystemResult:
    info = llm.registry.get(model)
    msgs = [{"role": "system", "content": "You are a careful expert problem solver."},
            {"role": "user", "content": TEMPLATE.format(problem=item.problem, fmt=FORMAT.get(item.answer_type, "a short answer"))}]
    before = (meter.usd, meter.calls, meter.out_tokens, meter.estimated_calls)
    t0 = time.monotonic()
    res = await llm.complete(model, msgs, stage="eval:single", ctx=llm.CallContext(meter=meter, label=f"single:{item.id}"),
                             max_tokens=1500, reasoning_budget=reasoning_budget if info.thinking else None, allow_fallback=False)
    return SystemResult(_fallback_final(res.text), meter.usd - before[0], time.monotonic() - t0, meter.calls - before[1],
                        meter.out_tokens - before[2], meter.estimated_calls > before[3], {"model": res.model, "finish": res.finish})


async def run_hive(item: Item, meter, *, mode: str = "think", open_only: bool = True, time_limit_s: float = 600,
                   ladder: bool = True) -> SystemResult:
    before = (meter.usd, meter.calls, meter.out_tokens, meter.estimated_calls)
    t0 = time.monotonic()
    run = HiveRun(run_id=f"eval-{item.id}-{int(t0 * 1000) % 10**8}", question=item.problem, ctx=llm.CallContext(meter=meter, label=item.id),
                  session=SessionContext(), mode=mode, open_only=open_only, allow_frontier_referee=not open_only,
                  hints={"answer_type": item.answer_type, "domain": "math", "verifiability": "exec",
                         "answer_format": FORMAT.get(item.answer_type, "a short answer")},
                  time_limit_s=time_limit_s, ladder=ladder)
    out = await solve(run)
    st = out.state
    detail = {"tier": st.tier.tier, "p": round(out.answer.p, 4), "stop": st.stop_reason, "candidates": len(st.candidates),
              "clusters": {k: len(c.members) for k, c in st.clusters.items()},
              "models": sorted({c.model for c in st.candidates.values()}),
              "verifiers": [f"{v.verifier.split(':')[0]}={v.verdict}@{v.cluster_key}" for v in st.verifications if v.group != "format"],
              "actions": [a.kind for a in st.actions], "rungs": st.rungs, "verified": out.answer.verified,
              "evidence": out.answer.evidence}
    return SystemResult(out.answer.final, meter.usd - before[0], time.monotonic() - t0, meter.calls - before[1],
                        meter.out_tokens - before[2], meter.estimated_calls > before[3], {**detail, "_state": st})


async def run_cascade(cheap: str, specialist: str, item: Item, meter, *, reasoning_budget: int) -> SystemResult:
    """specs/22 `cascade:<cheap>><specialist>`: the cheap model's answer unless it is empty, then the specialist's."""
    first = await run_single(cheap, item, meter, reasoning_budget=reasoning_budget)
    if first.final not in (None, ""):
        return first
    second = await run_single(specialist, item, meter, reasoning_budget=reasoning_budget)
    return SystemResult(second.final, first.usd + second.usd, first.seconds + second.seconds, first.calls + second.calls,
                        first.tokens_out + second.tokens_out, first.estimated or second.estimated, {"escalated": True})


async def run_self_consistency(model: str, item: Item, meter, *, k: int = 3, reasoning_budget: int) -> SystemResult:
    """specs/22 `sc3:<model>`: k independent samples, majority vote on canonical answers (ties: the earliest)."""
    import asyncio
    from collections import Counter

    from app.engine import canonicalize
    runs = await asyncio.gather(*(run_single(model, item, meter, reasoning_budget=reasoning_budget) for _ in range(k)),
                                return_exceptions=True)
    ok = [r for r in runs if isinstance(r, SystemResult)]
    keyed = [(canonicalize.canonical_key(r.final, item.answer_type), r.final) for r in ok if r.final]
    votes = Counter(k_ for k_, _ in keyed if k_)
    final = None
    if votes:
        best = max(votes.values())
        final = next(f for k_, f in keyed if k_ and votes[k_] == best)
    return SystemResult(final, sum(r.usd for r in ok), max((r.seconds for r in ok), default=0.0), sum(r.calls for r in ok),
                        sum(r.tokens_out for r in ok), any(r.estimated for r in ok), {"votes": dict(votes), "samples": len(ok)})
