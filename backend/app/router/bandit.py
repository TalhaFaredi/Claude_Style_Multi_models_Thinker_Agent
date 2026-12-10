"""Single-model choice for T1 and T2 (spec 05 section 6 rule 1, 04 M12): Thompson draw minus cost per value."""
from __future__ import annotations

import random

from app.core import hiveconfig
from app.engine.state import Arm
from app.router import stats
from app.router.pool import PoolModel


def select_single(pool: list[PoolModel], *, cluster: str, V: float, explore: bool = True, rng: random.Random | None = None) -> Arm | None:
    """score = theta - cost / V. theta is a Thompson draw on at most exploration_share of runs, else the mean."""
    if not pool:
        return None
    rng = rng or random.Random()
    do_explore = explore and rng.random() < hiveconfig.hive().team.exploration_share

    def score(m: PoolModel) -> float:
        st = stats.get(m.model, cluster)
        theta = st.thompson(rng) if (do_explore and st.n > 0) else m.prior
        return theta - m.cost / V

    best = max(pool, key=score)
    return Arm(model=best.model, strategy="direct")
