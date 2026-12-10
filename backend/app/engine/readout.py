"""Choosing the answer (spec 03 section 4.6, 04 M6).

Score of answer group c:  sum over members of logit(p_model)          (weighted majority voting; p from arm stats)
                        + (n_c - 1) * ln(1/q)                         (agreement: wrong answers rarely coincide)
                        + kappa * sum over independence groups of mean(llr(verifier result))
q is the chance two independent wrong answers coincide (config readout.collision); a member from a family already in
the group adds only half of ln(1/q), because copies of one vendor make correlated mistakes (04 M4).
This is the likelihood ratio of "group c is right" against "no group is right" under independent errors, so
"None is right" has score none_prior_log_odds (0: a single answer then gets P = its model's accuracy).
P = softmax over groups and "none". Long text uses rubric scores; it is never averaged.
"""
from __future__ import annotations

import math

from app.core import hiveconfig
from app.engine import contracts
from app.engine.state import SHORT_TYPES, AnswerCluster, FinalAnswer, RunState, Usage
from app.engine.verifiers import fusion
from app.router.pool import prior_accuracy

EPS = 1e-6


def _logit(p: float) -> float:
    p = min(max(p, 0.02), 0.98)
    return math.log(p / (1 - p))


def model_weight(state: RunState, cand_id: str) -> float:
    c = state.candidates[cand_id]
    p = prior_accuracy(c.model, state.triage.cluster_id, state.triage.difficulty)
    if c.confidence is not None:
        p = 0.5 + (p - 0.5) * c.confidence
    return _logit(p)


def rebuild_clusters(state: RunState) -> None:
    """Groups from scratch: a superseded candidate (its author revised it in cross-examination) no longer votes."""
    old = state.clusters
    state.clusters = {}
    for cand in state.candidates.values():
        if cand.key is None or cand.superseded:
            continue
        cl = state.clusters.setdefault(cand.key, AnswerCluster(key=cand.key, preview=(cand.final or "")[:120],
                                                               p=old[cand.key].p if cand.key in old else 0.0))
        cl.members.append(cand.id)


def posterior(state: RunState, *, trusted_only: bool = False, apply: bool = True) -> dict[str, float]:
    cfg = hiveconfig.hive().readout
    rebuild_clusters(state)
    if not state.clusters:
        return {}
    scores = {}
    bonus = math.log(1 / cfg.collision.get(state.triage.answer_type, 0.3))
    for key, cl in state.clusters.items():
        votes = sum(model_weight(state, m) for m in cl.members)
        families: set[str] = set()
        for m in cl.members:
            fam = hiveconfig.family_of(state.candidates[m].model)
            if families:
                votes += bonus * (cfg.same_family_agreement_factor if fam in families else 1.0)
            families.add(fam)
        ev = fusion.evidence([v for v in state.verifications if v.cluster_key == key], state.triage.domain, cfg.kappa_shrink,
                             trusted_only=trusted_only)
        scores[key] = votes + ev
    none = cfg.none_prior_log_odds
    top = max([*scores.values(), none])
    z = sum(math.exp(s - top) for s in scores.values()) + math.exp(none - top)
    probs = {k: math.exp(s - top) / z for k, s in scores.items()}
    if apply:
        for k, cl in state.clusters.items():
            cl.log_odds, cl.p = scores[k], probs[k]
        state.p_none = math.exp(none - top) / z
    return probs


EXEC_GROUPS = ("exec", "crossexam_exec")


def evidence(state: RunState, key: str | None) -> list[str]:
    """specs/22 accept rule. E1 exec_pass, E2 agree:<families> (cross-family), E3 trusted:<model> (lower 90% bound of
    strong-label accuracy >= trusted_single_min_bound). Empty list = not accepted. A failed exec check on the answer
    vetoes acceptance (it is a check_fail trigger, not something agreement can outvote)."""
    if key is None or key not in state.clusters:
        return []
    results = [v for v in state.verifications if v.cluster_key == key and v.group in EXEC_GROUPS]
    if any(v.verdict == "fail" for v in results):
        return []
    acc = hiveconfig.hive().ladder.accept
    ev = ["exec_pass"] if any(v.verdict == "pass" for v in results) else []
    members = [state.candidates[m] for m in state.clusters[key].members]
    families = sorted({hiveconfig.family_of(c.model) for c in members})
    if acc.cross_family and len(families) >= 2:
        ev.append("agree:" + "+".join(families))
    for model in sorted({c.model for c in members}):
        if prior_accuracy(model, state.triage.cluster_id, state.triage.difficulty, for_accept=True) >= acc.trusted_single_min_bound:
            ev.append(f"trusted:{model}")
    return ev


def leader(state: RunState) -> AnswerCluster | None:
    tops = state.top()
    return tops[0] if tops else None


def _best_member(state: RunState, cl: AnswerCluster) -> str:
    def rank(cid: str):
        c = state.candidates[cid]
        exec_pass = any(v.candidate_id == cid and v.group == "exec" and v.verdict == "pass" for v in state.verifications)
        return (exec_pass, c.phase == "propose", model_weight(state, cid), -len(c.text))
    return max(cl.members, key=rank)


def explanation(state: RunState, chosen: AnswerCluster | None) -> str:
    n_models = len({c.model for c in state.candidates.values()})
    if not chosen:
        return "No answer could be read from the proposals."
    if len(state.clusters) == 1:
        agree = f"{len(chosen.members)} of {len(state.candidates)} proposals agree" if len(state.candidates) > 1 else "one model answered"
    else:
        others = ", ".join(f"{c.preview or c.key} ({len(c.members)})" for c in state.top()[1:3])
        agree = f"{len(chosen.members)} proposals gave {chosen.preview or chosen.key}; others: {others}"
    checks = sorted({v.verifier.split(":")[0].replace("_", " ") + (" passed" if v.verdict == "pass" else " failed")
                     for v in state.verifications if v.cluster_key == chosen.key and v.verdict != "abstain" and v.group != "format"})
    tail = f"; {', '.join(checks)}" if checks else ""
    return f"{n_models} model{'s' if n_models != 1 else ''}: {agree}{tail}. Confidence {round(chosen.p * 100)}%."


def final(state: RunState) -> FinalAnswer:
    posterior(state)
    total = Usage()
    for c in state.candidates.values():
        total.add(c.usage)
    for v in state.verifications:
        total.add(v.usage)
    if state.triage.answer_type not in SHORT_TYPES and state.candidates:
        score, cid = max((rubric_score(state, cid), cid) for cid in state.candidates)
        c = state.candidates[cid]
        return FinalAnswer(text=contracts.strip_contract(c.text), final=c.final, key=c.key, p=score, explanation=explanation_long(state, cid, score),
                           stop_reason=state.stop_reason or "done", candidate_id=cid, model=c.model, tier=state.tier.tier, usage=total,
                           low_confidence=score < 0.5)
    chosen = leader(state)
    if not chosen:
        best = next(iter(state.candidates.values()), None)
        return FinalAnswer(text=contracts.strip_contract(best.text) if best else "", final=None, key=None, p=0.0,
                           explanation=explanation(state, None), stop_reason=state.stop_reason or "no_answer",
                           candidate_id=best.id if best else None, model=best.model if best else None, tier=state.tier.tier, usage=total,
                           low_confidence=True)
    cid = _best_member(state, chosen)
    c = state.candidates[cid]
    ev = evidence(state, chosen.key)
    low = chosen.p < 0.5 or state.p_none > chosen.p or not ev
    return FinalAnswer(text=contracts.strip_contract(c.text), final=c.final, key=chosen.key, p=chosen.p,
                       explanation=explanation(state, chosen) + ("" if ev else " Not checked."), stop_reason=state.stop_reason or "done",
                       candidate_id=cid, model=c.model, tier=state.tier.tier, usage=total, low_confidence=low, evidence=ev,
                       verified=bool(ev), rungs=list(state.rungs))


def rubric_score(state: RunState, cid: str) -> float:
    """Best rubric score a judge gave this draft; 0.5 when it was not judged."""
    scores = [v.score for v in state.verifications if v.candidate_id == cid and v.score is not None]
    return max(scores) if scores else 0.5


def explanation_long(state: RunState, cid: str, score: float) -> str:
    n = len(state.candidates)
    return (f"{n} drafts written; picked the one the reviewers scored highest ({round(score * 100)}%)." if n > 1
            else "One model wrote the answer.")
