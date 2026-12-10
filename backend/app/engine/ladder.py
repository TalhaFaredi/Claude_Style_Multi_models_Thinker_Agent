"""Cascade-first HIVE (specs/22-cascade-first.md): one cheap model answers, evidence decides, pay for more only when
evidence is missing. The team (T3, T4) is the last rung, not the first.

    R1 solve      first model of solver_order (cheap), R1 reasoning budget, no same-model retry
    R2 check      exec_math when the answer type allows it          pass -> accept (E1); fail -> R4; abstain -> R3
    R3 second     next solver of a different family                 equal -> accept (E2); different -> R4
    R4 specialist specialist.open (open only) or specialist.max     equal to an earlier answer -> accept; else R5 or unverified
    R5 team       the T3 (think) or T4 (deep) loop in controller

Accept only with evidence (readout.evidence): E1 exec pass, E2 cross-family agreement, E3 trusted model.
Without evidence at the top allowed rung the best answer is returned marked verified: false.
"""
from __future__ import annotations

from dataclasses import dataclass

from app import llm
from app.core import hiveconfig
from app.engine import readout
from app.engine.proposer import propose
from app.engine.run import HiveRun
from app.engine.state import Arm, Candidate, RunState
from app.engine.verifiers import checks
from app.llm import reasoning
from app.llm.pricing import expected_call_cost
from app.router import pool

CHECKABLE = ("number", "expression")


def applies(run: HiveRun, state: RunState) -> bool:
    cfg = hiveconfig.hive().ladder
    return run.ladder and run.mode in cfg.enabled_for and state.triage.answer_type in cfg.answer_types


def r1_budget(answer_type: str) -> int:
    return max(512, hiveconfig.hive().ladder.r1_max_output_tokens - reasoning.answer_reserve(answer_type))


def cap_for(run: HiveRun, mode: str) -> float:
    """Question cap for the ladder: the T3 cap (T4 in deep mode), never above the user's budget."""
    tier = "T4" if mode == "deep" else "T3"
    return min(hiveconfig.hive().tier(tier).max_cost_usd, run.spent() + run.remaining_budget())


def _families(state: RunState) -> set[str]:
    return {hiveconfig.family_of(c.model) for c in state.candidates.values()}


def _accepted(state: RunState) -> str | None:
    readout.posterior(state)
    for cl in state.top():
        if readout.evidence(state, cl.key):
            return cl.key
    return None


@dataclass
class LadderResult:
    next: str                     # "done" or "team" (hand over to the R5 loop)
    trigger: str | None = None    # the last escalation trigger seen


async def _ask(run: HiveRun, state: RunState, model: str, rung: str, cap: float, tokens: int, add) -> Candidate | None:
    """One proposal on a rung, booked against the cap before launch. An empty answer bans the model for this run."""
    info = llm.registry.get(model)
    budget = r1_budget(state.triage.answer_type) if info.thinking else None
    expected = expected_call_cost(info, tokens, int(0.7 * (budget or 0)) + reasoning.answer_reserve(state.triage.answer_type))
    if not run.reserve(rung, expected, cap):
        state.rungs.append(f"{rung}:over_cap")
        return None
    try:
        cand = await propose(run, state, Arm(model=model, strategy="direct"), reasoning_budget=budget, ladder=True)
    except llm.LLMError:
        run.failed_models.add(model)
        state.rungs.append(f"{rung}:error")
        return None
    finally:
        run.release(rung)
    add(state, cand)
    state.rungs.append(f"{rung}:{model}")
    if cand.key is None:
        run.failed_models.add(model)        # specs/22 3.4: never called again in this run
    return cand


async def _check(run: HiveRun, state: RunState, cap: float, tokens: int) -> str:
    """R2. Returns pass | fail | abstain for the current leader."""
    writer = pool.role_model("judge", open_only=run.open_only)
    if not writer or not run.sandbox_ok:
        return "abstain"
    if not run.reserve("R2", expected_call_cost(llm.registry.get(writer), tokens + 400, 1700), cap):
        state.rungs.append("R2:over_cap")
        return "abstain"
    try:
        readout.posterior(state)
        results = await checks.exec_math(run, state)
    finally:
        run.release("R2")
    state.verifications += results
    state.done_actions.add("exec_math:::")
    state.rungs.append("R2:exec_math")
    lead = readout.leader(state)
    mine = [v for v in results if lead and v.cluster_key == lead.key]
    return mine[0].verdict if mine else "abstain"


async def solve_short(run: HiveRun, state: RunState, tokens: int, add) -> LadderResult:
    """Runs R1 to R4. `add(state, cand)` registers a candidate (controller._add_candidate: free checks included)."""
    mode = run.mode
    cap = cap_for(run, mode)
    checkable = state.triage.answer_type in CHECKABLE
    solvers = [m for m in pool.solver_order(state.triage.cluster_id, state.triage.domain, open_only=run.open_only)
               if m not in run.failed_models]
    if not solvers:
        return LadderResult("team" if mode in ("think", "deep") else "done", "empty")

    # R1
    first = await _ask(run, state, solvers[0], "R1", cap, tokens, add)
    trigger = "empty" if first is None or first.key is None else None
    exec_ran = False
    # R2
    if trigger is None:
        if checkable:
            verdict = await _check(run, state, cap, tokens)
            exec_ran = verdict != "abstain"
            if verdict == "pass":
                return LadderResult("done")
            trigger = "check_fail" if verdict == "fail" else "no_evidence"
        else:
            trigger = "no_evidence"
    if mode == "fast" and trigger == "no_evidence":
        return LadderResult("done", trigger)

    # R3: a second opinion from another family (fast mode skips it; empty skips it except in think and deep)
    if mode != "fast" and (trigger == "no_evidence" or (trigger == "empty" and mode in ("think", "deep"))):
        fams = _families(state)
        second = next((m for m in solvers[1:] if m not in run.failed_models and hiveconfig.family_of(m) not in fams), None)
        if second:
            c3 = await _ask(run, state, second, "R3", cap, tokens, add)
            if c3 is not None and c3.key is not None:
                if _accepted(state):
                    return LadderResult("done")
                trigger = "disagree" if any(c.key and c.key != c3.key for c in state.candidates.values()) else "no_evidence"
            else:
                trigger = "empty"

    # R4: the specialist
    spec = next((m for m in pool.specialists(open_only=run.open_only) if m not in run.failed_models), None)
    if spec:
        c4 = await _ask(run, state, spec, "R4", cap, tokens, add)
        if _accepted(state):
            return LadderResult("done")
        if c4 is not None and c4.key is not None and checkable and not exec_ran:
            # No check has spoken yet (R1 was empty or R2 abstained): one check on the specialist's answer.
            if await _check(run, state, cap, tokens) == "pass" or _accepted(state):
                return LadderResult("done")
        trigger = "no_evidence" if c4 is not None and c4.key is not None else "empty"

    # R5
    return LadderResult("team" if mode in ("think", "deep") else "done", trigger)


def replay_policy(rows: list[dict], cheap: str, specialist: str) -> tuple[int, float, list[str]]:
    """Pure replay (scripts/replay_ladder.py, tests): the cheap system's recorded answer is used unless it is empty
    (no answer); then the specialist's recorded answer and cost are added. Returns (solved, usd per item, escalated)."""
    by: dict[str, dict[str, dict]] = {}
    for r in rows:
        by.setdefault(r["system"], {})[r["item"]] = r
    items = sorted(set(by[cheap]) & set(by[specialist]))
    solved, usd, escalated = 0, 0.0, []
    for item in items:
        first = by[cheap][item]
        usd += first["usd"]
        if first.get("pred") in (None, ""):
            second = by[specialist][item]
            usd += second["usd"]
            solved += bool(second["correct"])
            escalated.append(item)
        else:
            solved += bool(first["correct"])
    return solved, usd / max(1, len(items)), escalated
