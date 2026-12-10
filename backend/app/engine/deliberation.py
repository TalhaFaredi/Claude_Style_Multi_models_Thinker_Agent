"""Targeted cross-examination (spec 03 section 4.8) and escalation to a referee (section 4.9)."""
from __future__ import annotations

import asyncio
import re

from app import prompts, sandbox
from app.engine import canonicalize, strategies
from app.engine.proposer import propose
from app.engine.run import HiveRun
from app.engine.state import Arm, Candidate, RunState, VerifierResult

_DECISIVE = re.compile(r"^\s*DECISIVE_CHECK\s*:\s*(.+)$", re.M | re.I)
_CHOICE = re.compile(r"^\s*CHOICE\s*:\s*(\S+)", re.M | re.I)


def _evidence(state: RunState, keys: tuple[str, ...]) -> str:
    lines = [f"- check '{v.verifier.split(':')[0]}' on answer {v.cluster_key}: {v.verdict}{' (' + v.notes + ')' if v.notes else ''}"
             for v in state.verifications if v.cluster_key in keys and v.verdict != "abstain" and v.group != "format"]
    return "\n".join(lines) or "No automatic check separated the answers yet."


async def _run_decisive(state: RunState, cand: Candidate) -> VerifierResult | None:
    """A decisive check that is Python code is run by the system; its printed value must match a group."""
    m = _DECISIVE.findall(cand.text)
    if not m or "print(" not in m[-1]:
        return None
    code = m[-1].strip().strip("`")
    out = await sandbox.run_python(code.replace("; ", "\n"), timeout_s=15)
    if not out.ok or not out.stdout.strip():
        return None
    value = out.stdout.strip().splitlines()[-1]
    key = canonicalize.canonical_key(value, state.triage.answer_type)
    target = cand.key
    if key is None or target is None:
        return None
    return VerifierResult(candidate_id=cand.id, cluster_key=target, verifier="crossexam_exec", group="crossexam_exec",
                          verdict="pass" if key == target else "fail", notes=f"decisive check printed {value[:60]}", trusted=True)


async def cross_examine(run: HiveRun, state: RunState, keys: tuple[str, str]) -> tuple[list[tuple[str, Candidate]], list[VerifierResult]]:
    """One round: each top-group author re-checks the first divergent step with the evidence against it.
    Returns (original candidate id, revised candidate) pairs; the revision replaces the original's vote."""
    a, b = state.clusters[keys[0]], state.clusters[keys[1]]
    ca, cb = state.candidates[a.members[0]], state.candidates[b.members[0]]
    evidence = _evidence(state, keys)

    async def one(own: Candidate, other: Candidate) -> Candidate:
        card = prompts.render("hive/cross_examiner", own_summary=f"{own.summary}\nYour final answer: {own.final}",
                              other_summary=f"{other.summary}\nIts final answer: {other.final}", evidence=evidence)
        return await propose(run, state, Arm(model=own.model, strategy=own.strategy), phase="deliberate", role_card_override=card,
                             role="cross_examiner")

    results = await asyncio.gather(one(ca, cb), one(cb, ca), return_exceptions=True)
    pairs = [(orig.id, r) for orig, r in zip((ca, cb), results) if isinstance(r, Candidate)]
    checks = [v for v in await asyncio.gather(*(_run_decisive(state, c) for _, c in pairs)) if v]
    return pairs, checks


async def referee(run: HiveRun, state: RunState, model: str) -> tuple[Candidate | None, VerifierResult | None]:
    """The strongest allowed model solves or picks, with the evidence. Its answer is a new vote plus a strong judge result."""
    tops = state.top()[:2]
    listing = "\n\n".join(f"[C{i + 1}] final answer: {state.candidates[c.members[0]].final}\nHow it got there: {state.candidates[c.members[0]].summary}"
                          for i, c in enumerate(tops))
    card = prompts.render("hive/referee", candidates=listing, evidence=_evidence(state, tuple(c.key for c in tops)),
                          answer_format=strategies.answer_format(state.triage, run.hints))
    cand = await propose(run, state, Arm(model=model, strategy="direct"), phase="referee", role_card_override=card, role="referee")
    m = _CHOICE.findall(cand.text)
    if m and m[-1].upper().startswith("C") and m[-1][1:].isdigit() and 1 <= int(m[-1][1:]) <= len(tops):
        picked = tops[int(m[-1][1:]) - 1]
        cand.key, cand.final = picked.key, cand.final or state.candidates[picked.members[0]].final
    if cand.key is None:
        return cand, None
    return cand, VerifierResult(candidate_id=cand.id, cluster_key=cand.key, verifier="referee", group="referee", verdict="pass",
                                notes=f"referee {model} chose this answer")
