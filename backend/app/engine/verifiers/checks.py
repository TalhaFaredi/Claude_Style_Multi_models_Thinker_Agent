"""The verifiers HIVE runs (spec 03 section 4.5).

free:  format (contract followed, answer readable)
paid:  exec_math (independent program from a different family, run in the sandbox; one run checks every group),
       judge_pairwise (cross-family judge, both orders), judge_rubric (long text).
exec_code needs the Docker/microVM sandbox for arbitrary code and abstains without it.
"""
from __future__ import annotations

import dataclasses
import re

from app import llm, prompts, sandbox
from app.core import hiveconfig
from app.engine import canonicalize, contracts, strategies
from app.engine.proposer import usage_of
from app.engine.run import HiveRun
from app.engine.state import SHORT_TYPES, AnswerCluster, Candidate, RunState, VerifierResult
from app.router.pool import role_model

_ANSWER_LINE = re.compile(r"^\s*ANSWER\s*=\s*(.+?)\s*$", re.M)


def format_check(state: RunState, cand: Candidate) -> VerifierResult | None:
    """Free. Short answer types must end with a readable FINAL answer."""
    if state.triage.answer_type not in SHORT_TYPES:
        return None
    ok = cand.final is not None and cand.key is not None and not cand.key.startswith("text:") \
        if state.triage.answer_type in ("number", "choice") else cand.final is not None
    return VerifierResult(candidate_id=cand.id, cluster_key=cand.key, verifier="format", group="format",
                          verdict="pass" if ok else "fail", notes="" if ok else "no readable final answer")


def _families(state: RunState, keys: list[str]) -> set[str]:
    return {hiveconfig.family_of(state.candidates[m].model) for k in keys for m in state.clusters[k].members}


async def _utility(run: HiveRun, model: str, system: str, user: str, *, stage: str, max_tokens: int,
                   reasoning_budget: int | None = None) -> llm.ChatResult | None:
    info = llm.registry.get(model)
    try:
        return await llm.complete(model, [{"role": "system", "content": system}, {"role": "user", "content": user}], stage=stage,
                                  ctx=dataclasses.replace(run.ctx, label=stage), max_tokens=max_tokens, temperature=0.0,
                                  reasoning_budget=(reasoning_budget if info.thinking else None), allow_fallback=False,
                                  session_id=f"{run.run_id}:{model}")
    except llm.LLMError:
        return None


async def exec_math(run: HiveRun, state: RunState) -> list[VerifierResult]:
    """One independent program for the question; pass for the group whose answer it computes, fail for the others."""
    keys = [c.key for c in state.top()]
    writer = role_model("judge", exclude_families=_families(state, keys[:1]), open_only=run.open_only) or role_model("coder", open_only=run.open_only)
    if not writer or not keys:
        return []
    system = prompts.render("hive/verifier_program", answer_format=strategies.answer_format(state.triage, run.hints))
    user = f"<problem>\n{run.question}\n</problem>"
    usage_total, value, notes = None, None, "no program"
    msgs_user = user
    for attempt in range(2):   # one repair turn when the program fails to run
        res = await _utility(run, writer, system, msgs_user, stage="hive:verify:exec_math", max_tokens=1600, reasoning_budget=1024)
        if res is None:
            break
        usage_total = usage_of(res) if usage_total is None else (usage_total.add(usage_of(res)) or usage_total)
        block = contracts.code_block(res.text)
        if not block:
            notes = "the checker wrote no program"
            break
        out = await sandbox.run_python(block[1], timeout_s=25)
        lines = _ANSWER_LINE.findall(out.stdout)
        if out.ok and lines:
            value = lines[-1].strip()
            break
        notes = f"program error: {out.error or 'no ANSWER line'}"[:200]
        msgs_user = f"{user}\n\nYour previous program failed: {notes}. Write a corrected program."
    first = state.clusters[keys[0]].members[0]
    if value is None or value.upper() == "UNVERIFIABLE":
        return [VerifierResult(candidate_id=first, cluster_key=keys[0], verifier=f"exec_math:{writer}", group="exec", verdict="abstain",
                               notes=notes if value is None else "not computable by a program", usage=usage_total or usage_of(llm.ChatResult()))]
    computed = canonicalize.canonical_key(value, state.triage.answer_type)
    results = []
    for i, k in enumerate(keys):
        match = computed == k or canonicalize.equivalent(value, state.candidates[state.clusters[k].members[0]].final or "", state.triage.answer_type)
        results.append(VerifierResult(candidate_id=state.clusters[k].members[0], cluster_key=k, verifier=f"exec_math:{writer}", group="exec",
                                      verdict="pass" if match else "fail", notes=f"program computed {value[:80]}", trusted=True,
                                      usage=(usage_total if i == 0 and usage_total else usage_of(llm.ChatResult()))))
    return results


async def judge_pairwise(run: HiveRun, state: RunState, a: AnswerCluster, b: AnswerCluster) -> list[VerifierResult]:
    """Cross-family judge, run in both orders; a verdict counts only when both orders agree (position-bias guard)."""
    judge = role_model("judge", exclude_families=_families(state, [a.key, b.key]), open_only=run.open_only)
    if not judge:
        return []
    ca, cb = state.candidates[a.members[0]], state.candidates[b.members[0]]
    evidence = "\n".join(f"- {v.verifier.split(':')[0]} on answer {v.cluster_key}: {v.verdict} {v.notes}"
                         for v in state.verifications if v.cluster_key in (a.key, b.key) and v.verdict != "abstain") or "none"
    votes, usage = [], None
    for first, second in ((ca, cb), (cb, ca)):
        user = prompts.render("hive/judge_pairwise", question=run.question, solution_a=first.text[-6000:], solution_b=second.text[-6000:],
                              evidence=evidence)
        res = await _utility(run, judge, "You are a careful, impartial judge. Return JSON only.", user, stage="hive:verify:judge_pairwise",
                             max_tokens=300, reasoning_budget=0)
        if res is None:
            return []
        usage = usage_of(res) if usage is None else (usage.add(usage_of(res)) or usage)
        data = llm.parse_json(res.text) or {}
        w = str(data.get("winner", "tie")).upper()
        votes.append(first.key if w == "A" else second.key if w == "B" else None)
    winner = votes[0] if votes[0] == votes[1] else None
    group = f"judge:{hiveconfig.family_of(judge)}"
    out = []
    for c, u in ((a, usage), (b, None)):
        verdict = "abstain" if winner is None else ("pass" if winner == c.key else "fail")
        out.append(VerifierResult(candidate_id=c.members[0], cluster_key=c.key, verifier=f"judge_pairwise:{judge}", group=group,
                                  verdict=verdict, notes="orders disagreed" if winner is None else "", usage=u or usage_of(llm.ChatResult())))
    return out


async def judge_rubric(run: HiveRun, state: RunState, cand: Candidate) -> VerifierResult | None:
    """Long text: score against a rubric derived from the request (cross-family judge)."""
    judge = role_model("judge", exclude_families={hiveconfig.family_of(cand.model)}, open_only=run.open_only)
    if not judge:
        return None
    rubric = "R1: answers exactly what was asked\nR2: factually correct\nR3: follows the requested format and length\nR4: clear and specific"
    user = prompts.render("hive/judge_rubric", request=run.question, rubric=rubric, answer=contracts.strip_contract(cand.text)[-8000:])
    res = await _utility(run, judge, "You grade answers strictly. Return JSON only.", user, stage="hive:verify:judge_rubric",
                         max_tokens=400, reasoning_budget=0)
    if res is None:
        return None
    data = llm.parse_json(res.text) or {}
    try:
        score = max(0.0, min(1.0, float(data.get("overall", 0.5))))
    except (TypeError, ValueError):
        score = 0.5
    return VerifierResult(candidate_id=cand.id, cluster_key=cand.key, verifier=f"judge_rubric:{judge}", group=f"judge:{hiveconfig.family_of(judge)}",
                          verdict="pass" if score >= 0.7 else "fail", score=score, notes="; ".join(map(str, data.get("factual_errors") or []))[:300],
                          usage=usage_of(res))
