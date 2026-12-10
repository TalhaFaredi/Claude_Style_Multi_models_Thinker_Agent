"""Adaptive stop (spec 04 M7): stop asking for answers once the leader is clearly ahead."""
from __future__ import annotations

from math import comb

import mpmath

from app.engine.readout import evidence, model_weight, posterior
from app.engine.state import RunState


def p_leader_beats_second(a: float, b: float) -> float:
    """1 - I_0.5(a + 1, b + 1). Exact binomial form for whole numbers, regularized incomplete beta otherwise."""
    if float(a).is_integer() and float(b).is_integer():
        n = int(a) + int(b) + 1
        return 1 - sum(comb(n, j) for j in range(int(a) + 1, n + 1)) / 2 ** n
    return float(1 - mpmath.betainc(a + 1, b + 1, 0, 0.5, regularized=True))


def weighted_votes(state: RunState) -> tuple[float, float]:
    """(leader, second) vote totals, each vote weighted by model reliability (logit weights, floored at 0.1)."""
    totals = sorted((sum(max(0.1, model_weight(state, m)) for m in cl.members) for cl in state.clusters.values()), reverse=True)
    return (totals[0] if totals else 0.0, totals[1] if len(totals) > 1 else 0.0)


def confident(state: RunState) -> bool:
    """Stop when the posterior counting only trusted verifiers passes tau, or the vote rule does and no exec check failed the leader."""
    tau = state.tier.tau
    if not state.clusters:
        return False
    probs = posterior(state, trusted_only=True, apply=False)
    lead = max(probs, key=probs.get)
    if not evidence(state, lead):
        return False   # specs/22 3.3: no evidence (check pass, cross-family agreement, trusted model), no stop
    if tau <= 0:
        return True
    if probs[lead] >= tau:
        return True
    exec_failed = any(v.cluster_key == lead and v.group in ("exec", "crossexam_exec") and v.verdict == "fail" for v in state.verifications)
    a, b = weighted_votes(state)
    return len(state.candidates) >= 2 and not exec_failed and p_leader_beats_second(a, b) >= tau and probs[lead] >= tau - 0.1
