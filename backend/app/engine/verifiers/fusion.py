"""Combining weak checkers (spec 04 M6): sum log-likelihood ratios, one vote per independence group, shrink by kappa."""
from __future__ import annotations

import math
from collections import defaultdict

from app.engine.state import VerifierResult
from app.engine.verifiers.base import llr, rates


def evidence(results: list[VerifierResult], domain: str, kappa: float, *, trusted_only: bool = False) -> float:
    """kappa * sum over groups of mean(llr) for one answer group."""
    by_group: dict[str, list[float]] = defaultdict(list)
    for r in results:
        if r.verdict == "abstain":
            continue
        a, b, trusted = rates(r.verifier.split(":")[0], domain)
        if trusted_only and not trusted:
            continue
        by_group[r.group].append(llr(r.verdict, a, b))
    return kappa * sum(sum(v) / len(v) for v in by_group.values())


def fuse_example(prior: float, checks: list[tuple[str, float, float]], kappa: float) -> float:
    """Worked-example helper for 04 M6: prior probability and (verdict, a, b) checks -> posterior."""
    logit = math.log(prior / (1 - prior)) + kappa * sum(llr(v, a, b) for v, a, b in checks)
    return 1 / (1 + math.exp(-logit))
