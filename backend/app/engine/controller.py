"""The HIVE controller (spec 03 section 4.7, 20 P6.8): triage, tier, team, then the value-of-computation loop.

    launch the first wave in parallel -> on every finished proposal or check: group answers, free checks, posterior
    -> stop if confident / over budget / out of time -> else start the action with the highest positive net value
    -> T2 that ends unsure escalates to T3 -> cancel what is still running (stop broadcast) -> readout
"""
from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass

from app import llm
from app.core import db, hiveconfig
from app.core.costmeter import BudgetExceeded
from app.core.tokens import estimate_tokens
from app.engine import deliberation, ladder, readout, stopping, tiers, triage, voc
from app.engine.proposer import propose
from app.engine.run import HiveRun
from app.engine.state import SHORT_TYPES, Arm, Candidate, FinalAnswer, RunState, VerifierResult
from app.engine.verifiers import checks
from app.router import bandit, coverage, pool, stats


class NoModels(RuntimeError):
    """No proposer model is usable (catalog not loaded, prices unknown, or all filtered out)."""


@dataclass
class Outcome:
    answer: FinalAnswer
    state: RunState


def _input_tokens(run: HiveRun) -> int:
    return estimate_tokens(run.question) + sum(estimate_tokens(s) for s in run.session.session) \
        + sum(estimate_tokens(c) for _, c in run.session.history) + 1200


def _team(run: HiveRun, state: RunState, input_tokens: int, exclude: set[str] = frozenset()) -> list[Arm]:
    tri, tier = state.triage, state.tier
    models = pool.proposer_pool(cluster=tri.cluster_id, difficulty=tri.difficulty, tier=tier.tier, value_usd=tier.value_usd,
                                answer_type=tri.answer_type, input_tokens=input_tokens, open_only=run.open_only, pinned=run.pinned)
    if not models:
        raise NoModels("No proposer model is available. Check the OpenRouter key and model catalog, or pick models explicitly.")
    if tier.k_max <= 1:
        arm = bandit.select_single(models, cluster=tri.cluster_id, V=tier.value_usd, explore=not run.pinned)
        team = [arm] if arm else []
    else:
        team = coverage.select_team(models, cluster=tri.cluster_id, domain=tri.domain, V=tier.value_usd, k_max=tier.k_max,
                                    sandbox_ok=run.sandbox_ok)
    team = [a for a in team if a.key not in exclude and a.model not in run.failed_models]
    if tri.domain == "math" and tri.answer_type in SHORT_TYPES:
        # specs/22 section 4: the open specialist leaves the first wave of proposers for short math answers.
        late = set(hiveconfig.ladder_roles()["specialist"].get("open") or [])
        team = [a for a in team if a.model not in late] + [a for a in team if a.model in late]
    return team


def _set_tier(state: RunState, run: HiveRun, name: str, reason: str) -> None:
    t = hiveconfig.hive().tier(name)
    state.tier = state.tier.model_copy(update={
        "tier": name, "k_max": t.k_max, "first_wave": t.first_wave, "tau": t.tau, "max_latency_s": t.max_latency_s,
        "max_cost_usd": min(t.max_cost_usd, run.spent() + run.remaining_budget()), "allow_cross_exam": bool(t.cross_exam),
        "max_rounds": t.max_rounds, "allow_escalation": bool(t.referee), "reason": reason})


def _escalate(state: RunState, run: HiveRun) -> bool:
    """T2 -> T3 when the checks leave doubt (03 section 4.2)."""
    target = hiveconfig.hive().tier(state.tier.tier).escalate_to
    if not target or run.mode == "fast":
        return False
    t = hiveconfig.hive().tier(target)
    state.tier = state.tier.model_copy(update={
        "tier": target, "k_max": t.k_max, "first_wave": t.first_wave, "tau": t.tau, "max_latency_s": t.max_latency_s,
        "max_cost_usd": min(t.max_cost_usd, run.spent() + run.remaining_budget()), "allow_cross_exam": bool(t.cross_exam),
        "max_rounds": t.max_rounds, "allow_escalation": bool(t.referee), "reason": state.tier.reason + "; escalated after checks"})
    return True


def _log_decision(run: HiveRun, state: RunState, action: voc.Action, p_before: float, cost: float) -> None:
    if stats.FROZEN:
        return
    db.run("INSERT INTO engine_decisions(ts,run_id,tier,domain,answer_type,action,detail,p_before,p_after,predicted_gain,predicted_cost,actual_cost) "
           "VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
           (db.now(), run.run_id, state.tier.tier, state.triage.domain, state.triage.answer_type, action.kind, voc.bucket(p_before),
            p_before, state.p_top(), action.dp, action.cost, cost))


async def _readout_event(run: HiveRun, state: RunState) -> None:
    await run.event("readout.update", {"clusters": [{"key": c.key, "preview": c.preview, "p": round(c.p, 4), "members": len(c.members)}
                                                    for c in state.top()[:5]]})


def _add_candidate(state: RunState, cand: Candidate) -> None:
    state.candidates[cand.id] = cand
    fc = checks.format_check(state, cand)
    if fc:
        state.verifications.append(fc)


async def solve(run: HiveRun) -> Outcome:
    tri = await triage.triage(run.question, has_files=run.has_files, has_history=bool(run.session.history), ctx=run.ctx,
                              hints=run.hints, open_only=run.open_only)
    await run.event("run.triage", {"domain": tri.domain, "difficulty": round(tri.difficulty, 2), "verifiability": tri.verifiability,
                                   "answer_type": tri.answer_type, "label": tri.label()})
    tier = tiers.decide_tier(tri, run.mode, budget_usd=run.remaining_budget(), allow_referee=True)
    state = RunState(question=run.question, triage=tri, tier=tier)
    tokens = _input_tokens(run)
    if ladder.applies(run, state):
        await run.event("run.tier_selected", {"tier": "T2", "reason": f"{tri.label()}: one cheap model first, then a check",
                                              "team": [{"model": m, "strategy": "direct"} for m in
                                                       pool.solver_order(tri.cluster_id, tri.domain, open_only=run.open_only)[:1]]})
        res = await ladder.solve_short(run, state, tokens, _add_candidate)
        if res.next == "team":
            _set_tier(state, run, "T4" if run.mode == "deep" else "T3", f"{tri.label()}: no evidence after the ladder, asking a team")
            queue = _team(run, state, tokens, exclude={f"{c.model}|{c.strategy}" for c in state.candidates.values()})
            state.rungs.append(f"R5:{state.tier.tier}")
            await run.event("run.tier_selected", {"tier": state.tier.tier, "reason": state.tier.reason[:200],
                                                  "team": [{"model": a.model, "strategy": a.strategy} for a in queue]})
            if queue:
                await _loop(run, state, queue, tokens)
        state.stop_reason = state.stop_reason or ("ladder:accepted" if readout.evidence(state, getattr(readout.leader(state), "key", None))
                                                  else "ladder:unverified")
        return await _finish(run, state)
    queue = _team(run, state, tokens)
    if not queue:
        raise NoModels("No proposer model fits this question's budget and context.")
    await run.event("run.tier_selected", {"tier": tier.tier, "reason": tier.reason[:200],
                                          "team": [{"model": a.model, "strategy": a.strategy} for a in queue]})
    await _loop(run, state, queue, tokens)
    return await _finish(run, state)


async def _finish(run: HiveRun, state: RunState) -> Outcome:
    state.elapsed_s, state.spend_usd = run.elapsed(), run.spent()
    answer = readout.final(state)
    await run.event("readout.decision", {"chosen_key": answer.key or "", "p": round(answer.p, 4), "explanation": answer.explanation[:600],
                                         "stop_reason": _stop_enum(state.stop_reason)})
    await run.event("answer.completed", {"verified": answer.verified, "evidence": answer.evidence, "rungs": answer.rungs})
    _learn(state)
    return Outcome(answer, state)


def _stop_enum(reason: str | None) -> str:
    return reason if reason in ("confident", "budget", "time", "no_positive_value", "single_tier") else "no_positive_value"


async def _loop(run: HiveRun, state: RunState, queue: list[Arm], tokens: int) -> None:
    tasks: dict[asyncio.Task, tuple[voc.Action, float, float]] = {}
    first_tokens: dict[str, asyncio.Event] = {}

    def launch(action: voc.Action) -> bool:
        state.done_actions.add(action.ident)
        cap = min(state.tier.max_cost_usd, run.spent() + run.remaining_budget())
        if not run.reserve(action.ident, action.cost, cap):     # specs/22 3.4: in-flight work counts against the cap
            if action.arm in queue:
                queue.remove(action.arm)
            return False
        if action.kind == "propose":
            arm = action.arm
            queue.remove(arm)
            warm = first_tokens.get(arm.model)          # warm-then-fan-out (04 M2): same model waits for the first token
            ev = first_tokens.setdefault(arm.model, asyncio.Event())

            async def go(arm=arm, warm=warm, ev=ev):
                if warm is not None and not warm.is_set():
                    try:
                        await asyncio.wait_for(warm.wait(), 15)
                    except TimeoutError:
                        pass
                return await propose(run, state, arm, first_token=ev)
            coro = go()
        elif action.kind == "exec_math":
            coro = checks.exec_math(run, state)
        elif action.kind == "judge_pairwise":
            coro = checks.judge_pairwise(run, state, state.clusters[action.keys[0]], state.clusters[action.keys[1]])
        elif action.kind == "cross_exam":
            state.rounds += 1
            coro = deliberation.cross_examine(run, state, action.keys)  # type: ignore[arg-type]
        elif action.kind == "referee":
            coro = deliberation.referee(run, state, voc.referee_model(open_only=run.open_only, allow_frontier=run.allow_frontier_referee))
        else:
            coro = checks.judge_rubric(run, state, state.candidates[action.candidate_id])
        tasks[asyncio.create_task(coro)] = (action, state.p_top(), run.spent())
        return True

    tri = state.triage
    for arm in list(queue[: state.tier.first_wave]):
        cost = pool.proposal_cost(arm.model, state.tier.tier, state.tier.value_usd, tri.difficulty, tri.answer_type, tokens)
        launch(voc.Action("propose", 0.6, cost, state.tier.value_usd, arm=arm))

    t_start = time.monotonic()
    while True:
        limit = min(run.time_left(), state.tier.max_latency_s - (time.monotonic() - t_start))
        if tasks:
            done, _ = await asyncio.wait(tasks, timeout=max(0.01, limit), return_when=asyncio.FIRST_COMPLETED)
            if not done and not any(c.key for c in state.candidates.values()) and run.time_left() > 1:
                # The tier's latency target passed with no answer yet: wait (within the run's hard time limit) for the
                # proposals already paid for, instead of returning nothing.
                done, _ = await asyncio.wait(tasks, timeout=run.time_left(), return_when=asyncio.FIRST_COMPLETED)
            if not done:
                state.stop_reason = "time"
                break
            for t in done:
                action, p_before, spend_before = tasks.pop(t)
                run.release(action.ident)
                try:
                    result = t.result()
                except BudgetExceeded:
                    state.stop_reason = "budget"
                    continue
                except (llm.LLMError, asyncio.CancelledError) as e:
                    await run.event("status.line", {"text": f"A step failed and was skipped: {str(e)[:120]}"})
                    continue
                _apply(state, action, result)
                if action.kind == "propose" and isinstance(result, Candidate) and result.key is None:
                    run.failed_models.add(result.model)     # specs/22 3.4: an empty model is not called again
                readout.posterior(state)
                _log_decision(run, state, action, p_before, run.spent() - spend_before)
            readout.posterior(state)
            await _readout_event(run, state)
            if state.stop_reason == "budget":
                break
        if run.cancelled.is_set():
            state.stop_reason = "cancelled"
            break
        short = state.triage.answer_type in SHORT_TYPES
        if short and stopping.confident(state):
            state.stop_reason = "single_tier" if state.tier.tau <= 0 else "confident"
            break
        if not short and state.tier.k_max <= 1 and state.candidates:
            state.stop_reason = "single_tier"
            break
        if run.spent() >= state.tier.max_cost_usd:
            state.stop_reason = "budget"
            break
        if limit <= 0:
            state.stop_reason = "time"
            break
        in_flight = {a.ident for a, _, _ in tasks.values()}
        n_prop_flight = sum(1 for a, _, _ in tasks.values() if a.kind == "propose")
        actions = voc.enumerate_actions(state, queue, question=run.question, input_tokens=tokens, sandbox_ok=run.sandbox_ok,
                                        in_flight=in_flight, open_only=run.open_only, allow_frontier_referee=run.allow_frontier_referee,
                                        proposals_in_flight=n_prop_flight)
        queue[:] = [a for a in queue if a.model not in run.failed_models]
        room = min(run.remaining_budget(), state.tier.max_cost_usd - run.spent() - sum(run.inflight.values()))
        affordable = [a for a in actions if a.cost <= room]
        best = max(affordable, key=lambda a: a.net, default=None)
        if best is not None and best.net > 0:
            state.actions.append(_record(best, state))
            launch(best)
            continue
        if tasks:
            continue                                  # wait for in-flight work
        if short and state.p_top() < state.tier.tau and _escalate(state, run):
            queue[:] = _team(run, state, tokens, exclude={f"{c.model}|{c.strategy}" for c in state.candidates.values()})
            await run.event("run.tier_selected", {"tier": state.tier.tier, "reason": "Checks left doubt; asking more models",
                                                  "team": [{"model": a.model, "strategy": a.strategy} for a in queue]})
            continue
        state.stop_reason = "no_positive_value" if state.candidates else "no_answer"
        break
    if tasks:
        await run.bus.broadcast_stop("answer verified" if state.stop_reason == "confident" else "run finished")
        for t in tasks:
            t.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)   # cancelled calls are still metered (charged estimate)
    state.elapsed_s = run.elapsed()
    state.spend_usd = run.spent()


def _record(action: voc.Action, state: RunState):
    from app.engine.state import ActionRecord
    return ActionRecord(kind=action.kind, detail=action.arm.key if action.arm else ",".join(action.keys), predicted_gain=action.dp,
                        predicted_cost=action.cost, net=action.net, p_before=state.p_top())


def _apply(state: RunState, action: voc.Action, result) -> None:
    if action.kind == "propose" and isinstance(result, Candidate):
        _add_candidate(state, result)
    elif action.kind in ("exec_math", "judge_pairwise") and isinstance(result, list):
        state.verifications += [v for v in result if isinstance(v, VerifierResult)]
    elif action.kind == "cross_exam":
        pairs, found = result
        for orig_id, cand in pairs:
            if orig_id in state.candidates:
                state.candidates[orig_id].superseded = True
            _add_candidate(state, cand)
        state.verifications += found
    elif action.kind == "referee":
        cand, ver = result
        if cand:
            _add_candidate(state, cand)
        if ver:
            state.verifications.append(ver)
    elif action.kind == "judge_rubric" and isinstance(result, VerifierResult):
        state.verifications.append(result)


def _learn(state: RunState) -> None:
    """Weak labels from executable checks update arm statistics (05 section 7: exec verifier weight 0.8)."""
    exec_results = [v for v in state.verifications if v.group == "exec" and v.verdict != "abstain"]
    passed = {v.cluster_key for v in exec_results if v.verdict == "pass"}
    if not exec_results or len(passed) > 1:
        return
    for c in state.candidates.values():
        if c.phase != "propose" or c.key is None:
            continue
        correct = c.key in passed
        stats.record(f"{c.model}|{c.strategy}", state.triage.cluster_id, correct=correct, cost=c.usage.usd, source="exec")
        stats.record(c.model, state.triage.cluster_id, correct=correct, cost=c.usage.usd, source="exec")
