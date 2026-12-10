"""Value of computation (spec 04 M8, 03 section 4.7): do the next step only if dP * V - cost > 0.

dP comes from a gain table learned from logged decisions (engine_decisions) once a state bucket has 30 rows;
before that, defaults proportional to the remaining doubt (1 - P) are used. They reproduce the 04 M8 example:
at P = 0.80, unit tests 0.08, one more model 0.03, referee 0.10.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from app import llm
from app.core import db, hiveconfig
from app.engine.readout import rubric_score
from app.engine.state import SHORT_TYPES, Arm, RunState
from app.llm.pricing import expected_call_cost
from app.router import pool

DEFAULT_GAIN = {"propose": 0.15, "propose_disagree": 0.25, "exec_math": 0.40, "judge_pairwise": 0.30, "cross_exam": 0.35,
                "referee": 0.50, "judge_rubric": 0.20}
MIN_ROWS = 30


@dataclass
class Action:
    kind: str
    dp: float
    cost: float
    value_usd: float
    arm: Arm | None = None
    keys: tuple[str, ...] = field(default_factory=tuple)
    candidate_id: str | None = None

    @property
    def net(self) -> float:
        return self.dp * self.value_usd - self.cost

    @property
    def ident(self) -> str:
        return f"{self.kind}:{self.arm.key if self.arm else ''}:{'|'.join(self.keys)}:{self.candidate_id or ''}"


def bucket(p: float) -> str:
    return "lt50" if p < 0.5 else "50-80" if p < 0.8 else "80-90" if p < 0.9 else "ge90"


def learned_gain(state: RunState, kind: str) -> float | None:
    row = db.one("SELECT COUNT(*) n, AVG(p_after - p_before) g FROM engine_decisions WHERE action=? AND tier=? AND domain=? "
                 "AND answer_type=? AND detail=? AND p_after IS NOT NULL",
                 (kind, state.tier.tier, state.triage.domain, state.triage.answer_type, bucket(state.p_top())))
    return max(0.0, float(row["g"])) if row and row["n"] >= MIN_ROWS and row["g"] is not None else None


def expected_gain(state: RunState, kind: str) -> float:
    learned = learned_gain(state, kind.removesuffix("_disagree"))
    if learned is not None:
        return learned
    if kind == "propose" and not state.clusters:   # no readable answer yet: another proposal is worth as much as the first
        return 0.6
    p = state.p_top() if state.triage.answer_type in SHORT_TYPES else max((rubric_score(state, c) for c in state.candidates), default=0.5)
    return DEFAULT_GAIN[kind] * (1 - p)


def _tokens(text: str) -> int:
    return len(text) // 4 + 50


def enumerate_actions(state: RunState, queue: list[Arm], *, question: str, input_tokens: int, sandbox_ok: bool, in_flight: set[str],
                      open_only: bool, allow_frontier_referee: bool, proposals_in_flight: int) -> list[Action]:
    tier, tri, V = state.tier, state.triage, state.tier.value_usd
    actions: list[Action] = []
    done = state.done_actions | in_flight
    n_props = len([c for c in state.candidates.values() if c.phase == "propose"]) + proposals_in_flight
    if queue and n_props < tier.k_max:
        # Keep the team's order (coverage and vendor diversity first), but an arm whose price is not worth it does
        # not block the cheaper arms behind it: take the first queued arm with positive value.
        kind = "propose_disagree" if len(state.clusters) >= 2 else "propose"
        gain = expected_gain(state, kind)
        priced = [Action("propose", gain, pool.proposal_cost(a.model, tier.tier, V, tri.difficulty, tri.answer_type, input_tokens), V, arm=a)
                  for a in queue]
        actions.append(next((a for a in priced if a.net > 0), priced[0]))
    tops = state.top()
    if tri.answer_type in SHORT_TYPES:
        writer = pool.role_model("judge", open_only=open_only)
        if tri.answer_type in ("number", "expression") and sandbox_ok and tops and writer:
            cost = expected_call_cost(llm.registry.get(writer), input_tokens + 400, 1700)
            actions.append(Action("exec_math", expected_gain(state, "exec_math"), cost, V))
        if len(tops) >= 2 and tops[0].p - tops[1].p <= hiveconfig.hive().readout.pairwise_judge_margin and writer:
            solutions = sum(_tokens(state.candidates[c.members[0]].text[-6000:]) for c in tops[:2])
            cost = 2 * expected_call_cost(llm.registry.get(writer), _tokens(question) + solutions + 300, 300)
            actions.append(Action("judge_pairwise", expected_gain(state, "judge_pairwise"), cost, V, keys=tuple(sorted((tops[0].key, tops[1].key)))))
        min_p = hiveconfig.hive().readout.cross_exam_min_cluster_p
        if tier.allow_cross_exam and state.rounds < tier.max_rounds and len(tops) >= 2 and tops[1].p >= min_p:
            separating = any(v.verdict != "abstain" and v.cluster_key in (tops[0].key, tops[1].key) and v.group != "format"
                             for v in state.verifications)
            if separating or tri.verifiability == "exec":
                authors = [state.candidates[c.members[0]].model for c in tops[:2]]
                cost = sum(pool.proposal_cost(m, tier.tier, V, tri.difficulty, tri.answer_type, input_tokens + 1500) for m in authors)
                actions.append(Action("cross_exam", expected_gain(state, "cross_exam"), cost, V, keys=(tops[0].key, tops[1].key)))
        referee = referee_model(open_only=open_only, allow_frontier=allow_frontier_referee)
        if tier.allow_escalation and referee and len(state.candidates) >= 2 and state.p_top() < tier.tau:
            cost = pool.proposal_cost(referee, "T4", V, tri.difficulty, tri.answer_type, input_tokens + 2500)
            actions.append(Action("referee", expected_gain(state, "referee"), cost, V))
    elif len(state.candidates) >= 2:
        for cid in state.candidates:
            if not any(v.candidate_id == cid and v.score is not None for v in state.verifications):
                writer = pool.role_model("judge", open_only=open_only)
                if writer:
                    cost = expected_call_cost(llm.registry.get(writer), _tokens(question) + _tokens(state.candidates[cid].text), 400)
                    actions.append(Action("judge_rubric", expected_gain(state, "judge_rubric"), cost, V, candidate_id=cid))
    return [a for a in actions if a.ident not in done]


def referee_model(*, open_only: bool, allow_frontier: bool) -> str | None:
    spec = hiveconfig.roles()["referee"]
    ids = [spec.get("open")] + (list(spec.get("max") or []) if allow_frontier and not open_only else [])
    for mid in [m for m in ids if m]:
        if pool.usable(mid, open_only=False):
            return mid
    return None
