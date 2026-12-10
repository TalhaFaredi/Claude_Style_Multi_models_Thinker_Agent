"""Compute ladder (spec 03 section 4.2): how much thinking a question deserves.

User modes: auto | fast | think | deep | agent. The user's budget cap always wins over the tier's cost cap.
"""
from __future__ import annotations

from app.core import hiveconfig
from app.engine.state import TierDecision, TriageResult

ORDER = ["T0", "T1", "T2", "T3", "T4", "T5"]


def value_usd(mode: str, triage: TriageResult) -> float:
    """V, the value of a correct answer in dollars (04 M8)."""
    v = hiveconfig.hive().value_usd
    if mode == "fast":
        return v.fast
    if mode == "think":
        return v.think
    if mode == "deep":
        return v.deep
    if mode == "agent":
        return v.agent_task
    return v.auto_base + v.auto_per_difficulty * triage.difficulty


def _auto_tier(triage: TriageResult) -> str:
    pol = hiveconfig.hive().auto
    if triage.multi_step and triage.output_kind in ("file", "artifact"):
        return "T5"
    d = triage.difficulty
    if d < pol.t1_max_difficulty:
        return "T2" if (pol.t1_upgrade_if_exec and triage.verifiability == "exec") else "T1"
    if d < pol.t2_max_difficulty:
        return "T2"
    if d < pol.t3_max_difficulty:
        return "T3"
    return "T4"


def _clamp(tier: str, lo: str | None, hi: str | None) -> str:
    i = ORDER.index(tier)
    if lo:
        i = max(i, ORDER.index(lo))
    if hi:
        i = min(i, ORDER.index(hi))
    return ORDER[i]


def decide_tier(triage: TriageResult, mode: str = "auto", *, budget_usd: float | None = None, allow_referee: bool = True,
                floor: str | None = None) -> TierDecision:
    """floor: a minimum tier from an active skill's tier-hint (ignored in fast mode)."""
    cfg = hiveconfig.hive()
    pol = cfg.tier_policy
    if mode == "fast":
        tier = _clamp(_auto_tier(triage), None, pol["fast"]["max_tier"])
    elif mode == "think":
        tier = _clamp(_auto_tier(triage), pol["think"]["min_tier"], pol["think"]["max_tier"])
    elif mode == "deep":
        tier = pol["deep"]["tier"]
    elif mode == "agent":
        tier = pol["agent"]["tier"]
    else:
        tier = _auto_tier(triage)
    if floor and mode != "fast":
        tier = _clamp(tier, floor, None)
    if triage.domain == "chat" and mode in ("auto", "fast"):
        tier = "T1"
    if tier == "T5":
        tier = "T4"   # the agentic planner tier is a later phase (P7); its hard sub-questions use T4 meanwhile
    t = cfg.tier(tier)
    cap = t.max_cost_usd if budget_usd is None else min(t.max_cost_usd, budget_usd)
    reason = {"T1": "one strong-value model", "T2": "one model, then checks", "T3": "a small team with checks",
              "T4": "a team with checks, cross-examination and a referee"}[tier]
    return TierDecision(tier=tier, value_usd=value_usd(mode, triage), max_cost_usd=cap, max_latency_s=t.max_latency_s,
                        k_max=t.k_max, first_wave=t.first_wave, tau=t.tau if tier != "T1" else 0.0,
                        allow_escalation=bool(t.referee) and allow_referee, allow_cross_exam=bool(t.cross_exam),
                        max_rounds=t.max_rounds, reason=f"{triage.label()}: {reason}")
