"""Per (arm, cluster) statistics (spec 05 sections 5 and 7, 04 M12; specs/22 section 3.5).

Labels are weighted by source: benchmark 1.0, exec verifier 0.8, user feedback 0.5, judge 0.3.
Strong labels (benchmark and user) are also counted on their own: only they may let a single answer be
accepted without a check (E3), because exec and judge labels are what a check would have produced anyway.
Only ids, outcomes and costs are stored, never user text (17 section 11).
"""
from __future__ import annotations

import hashlib
import json
import random
from dataclasses import dataclass, field

import mpmath

from app.core import db

LABEL_WEIGHT = {"benchmark": 1.0, "exec": 0.8, "feedback": 0.5, "user": 0.5, "judge": 0.3}
STRONG_SOURCES = {"benchmark", "user"}
FROZEN = False   # evaluation runs freeze learning (specs/22 section 3.7): record() writes nothing


@dataclass
class ArmStats:
    arm: str
    cluster: str
    n: float = 0.0
    s: float = 0.0
    cost_sum: float = 0.0
    calls: int = 0
    solved: set[str] = field(default_factory=set)
    n_strong: float = 0.0
    s_strong: float = 0.0

    @property
    def acc_mean(self) -> float:
        """Beta posterior mean (s + 1) / (n + 2)."""
        return (self.s + 1) / (self.n + 2)

    @property
    def cost_mean(self) -> float | None:
        return self.cost_sum / self.calls if self.calls else None

    def thompson(self, rng: random.Random | None = None) -> float:
        """Draw theta ~ Beta(s + 1, n - s + 1)."""
        return (rng or random).betavariate(self.s + 1, max(self.n - self.s, 0) + 1)

    def strong_lower_bound(self, level: float = 0.90) -> float:
        """Lower one-sided `level` bound of Beta(s+1, n-s+1) over strong labels only."""
        return beta_lower_bound(self.s_strong, self.n_strong, level)


def beta_lower_bound(s: float, n: float, level: float = 0.90) -> float:
    """x with P(theta <= x) = 1 - level for theta ~ Beta(s + 1, n - s + 1) (bisection on the regularized beta)."""
    a, b, target = s + 1, max(n - s, 0) + 1, 1 - level
    lo, hi = 0.0, 1.0
    for _ in range(60):
        mid = (lo + hi) / 2
        if float(mpmath.betainc(a, b, 0, mid, regularized=True)) < target:
            lo = mid
        else:
            hi = mid
    return lo


def get(arm: str, cluster: str) -> ArmStats:
    row = db.one("SELECT * FROM arm_stats WHERE arm=? AND cluster=?", (arm, cluster))
    if not row:
        return ArmStats(arm, cluster)
    return ArmStats(arm, cluster, row["n"], row["s"], row["cost_sum"], row["calls"], set(json.loads(row["solved"] or "[]")),
                    row["n_strong"], row["s_strong"])


def record(arm: str, cluster: str, *, correct: bool | None, cost: float, source: str = "benchmark", item_id: str | None = None) -> None:
    """Add one outcome. correct=None records cost only (no label)."""
    if FROZEN:
        return
    st = get(arm, cluster)
    w = LABEL_WEIGHT.get(source, 0.3)
    if correct is not None:
        st.n += w
        st.s += w if correct else 0.0
        if source in STRONG_SOURCES:
            st.n_strong += 1
            st.s_strong += 1 if correct else 0
        if correct and item_id and source == "benchmark":
            st.solved.add(item_id)
    st.cost_sum += max(0.0, cost)
    st.calls += 1
    db.run("INSERT INTO arm_stats(arm,cluster,n,s,cost_sum,calls,solved,updated,n_strong,s_strong) VALUES(?,?,?,?,?,?,?,?,?,?) "
           "ON CONFLICT(arm,cluster) DO UPDATE SET n=excluded.n,s=excluded.s,cost_sum=excluded.cost_sum,calls=excluded.calls,"
           "solved=excluded.solved,updated=excluded.updated,n_strong=excluded.n_strong,s_strong=excluded.s_strong",
           (arm, cluster, st.n, st.s, st.cost_sum, st.calls, json.dumps(sorted(st.solved)), db.now(), st.n_strong, st.s_strong))


def known_items(cluster: str) -> int:
    """How many distinct dev items were solved by any arm in this cluster (coverage denominator proxy)."""
    rows = db.q("SELECT solved FROM arm_stats WHERE cluster=?", (cluster,))
    items: set[str] = set()
    for r in rows:
        items |= set(json.loads(r["solved"] or "[]"))
    return len(items)


def snapshot_hash() -> str:
    """Hash of everything the router has learned (reported with frozen evaluation runs)."""
    rows = db.q("SELECT arm, cluster, n, s, n_strong, s_strong, calls, solved FROM arm_stats ORDER BY arm, cluster")
    return hashlib.sha256(json.dumps([list(r) for r in rows]).encode()).hexdigest()[:16]
