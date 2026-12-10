"""Team selection (spec 03 section 4.3, 04 M9): coverage-greedy with a quality guard (Self-MoA)."""
from __future__ import annotations

from app.core import hiveconfig
from app.engine.state import Arm
from app.router import stats
from app.router.pool import DEFAULT_STRATEGIES, STRATEGIES, PoolModel


def select_team_from_stats(cluster: str, arms: list[tuple[Arm, float, float, set[str]]], V: float, k_max: int, n_dev: int,
                           delta: float) -> list[Arm]:
    """Spec code, verbatim logic. arms: (arm, accuracy, cost, solved dev ids)."""
    if not arms or n_dev <= 0:
        return []
    best = max(arms, key=lambda a: a[1] - a[2] / V)
    eligible = [a for a in arms if a[1] >= best[1] - delta]
    team, covered = [best], set(best[3])
    while len(team) < k_max:
        def gain(a):
            return len(a[3] - covered) / n_dev
        rest = [a for a in eligible if a not in team]
        nxt = max(rest, key=lambda a: gain(a) * V - a[2], default=None)
        if nxt is None or gain(nxt) * V - nxt[2] <= 0:
            break
        team.append(nxt)
        covered |= nxt[3]
    return [a[0] for a in team]


def select_team(pool: list[PoolModel], *, cluster: str, domain: str, V: float, k_max: int, sandbox_ok: bool = True) -> list[Arm]:
    """Ordered arms (first runs first). Uses labeled coverage data when the cluster has it, else the cold-start rule:
    rank by accuracy - cost/V, keep models within delta of the best, one arm per family first, then strategy diversity."""
    cfg = hiveconfig.hive().team
    strategies = [s for s in STRATEGIES.get(domain, DEFAULT_STRATEGIES) if s != "pot" or sandbox_ok]
    n_dev = stats.known_items(cluster)
    if n_dev >= 20:
        arms = []
        for m in pool:
            for s in strategies:
                if s == "pot" and not m.tools:
                    continue
                st = stats.get(f"{m.model}|{s}", cluster)
                if st.n >= 5:
                    arms.append((Arm(model=m.model, strategy=s), st.acc_mean, st.cost_mean or m.cost, st.solved))
        team = select_team_from_stats(cluster, arms, V, k_max, n_dev, cfg.delta_quality)
        if team:
            return team
    if not pool:
        return []
    best = max(pool, key=lambda m: m.prior - m.cost / V)
    eligible = sorted((m for m in pool if m.prior >= best.prior - cfg.delta_quality), key=lambda m: m.prior - m.cost / V, reverse=True)
    ordered, seen = [], set()
    for m in eligible:                       # one arm per vendor family first (lower error correlation, 04 M4)
        if m.family not in seen or not cfg.require_vendor_diversity:
            ordered.append(m)
            seen.add(m.family)
    ordered += [m for m in eligible if m not in ordered]
    team: list[Arm] = []
    for i in range(4 * k_max):               # arm i: model i and strategy i, round-robin; no repeated pair
        if len(team) >= k_max:
            break
        m = ordered[i % len(ordered)]
        for j in range(len(strategies)):
            s = strategies[(i + j) % len(strategies)]
            if (s != "pot" or m.tools) and not any(a.model == m.model and a.strategy == s for a in team):
                team.append(Arm(model=m.model, strategy=s))
                break
    return team
