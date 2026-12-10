"""The proposer pool for one run: eligible models, their prior accuracy and expected cost (spec 05)."""
from __future__ import annotations

from dataclasses import dataclass

from app import llm
from app.core import hiveconfig
from app.llm import reasoning
from app.llm.pricing import expected_call_cost
from app.router import stats

# Cold-start accuracy prior by overlay tier_quality (replaced by arm_stats once a cluster has labels).
TIER_PRIOR = {5: 0.80, 4: 0.72, 3: 0.62, 2: 0.55, 1: 0.50}
MIN_LABELS = 5.0

STRATEGIES = {
    "math": ["direct", "pot", "backward", "plan_solve", "skeptic", "analogy"],
    "science": ["direct", "skeptic", "plan_solve", "analogy", "backward"],
    "code": ["direct", "plan_solve", "skeptic"],
    "analysis": ["direct", "pot", "plan_solve", "skeptic"],
}
DEFAULT_STRATEGIES = ["direct", "plan_solve", "skeptic"]


@dataclass
class PoolModel:
    model: str
    family: str
    prior: float          # expected accuracy on this cluster and difficulty
    cost: float           # expected dollars per proposal
    tools: bool
    open_weights: bool


def prior_accuracy(model: str, cluster: str, difficulty: float, strategy: str | None = None, *, for_accept: bool = False) -> float:
    """Routing: labeled Beta mean when enough labels exist, else the tier prior shifted by difficulty.
    for_accept (specs/22 E3): the lower 90% bound over benchmark and user labels only; 0 without such labels."""
    st = stats.get(f"{model}|{strategy}" if strategy else model, cluster)
    if for_accept:
        return st.strong_lower_bound(0.90) if st.n_strong > 0 else 0.0
    if st.n >= MIN_LABELS:
        return st.acc_mean
    tier = int(hiveconfig.model_overlay(model).get("tier_quality") or llm.registry.get(model).tier + 2)
    base = TIER_PRIOR.get(max(1, min(5, tier)), 0.6)
    return max(0.25, min(0.95, base - 0.35 * (difficulty - 0.3)))


def proposal_cost(model: str, tier: str, value_usd: float, difficulty: float, answer_type: str, input_tokens: int) -> float:
    info = llm.registry.get(model)
    budget = reasoning.budget_for(tier, value_usd=value_usd, difficulty=difficulty, price_out_per_m=info.price_out) if info.thinking else 0
    out = int(0.7 * budget) + reasoning.answer_reserve(answer_type) // 2   # models rarely use the whole allowance
    return expected_call_cost(info, input_tokens, out, cached_share=0.3)


def usable(model: str, *, open_only: bool, min_context: int = 0) -> bool:
    if model not in llm.registry.models:
        return False
    info = llm.registry.get(model)
    if not (info.available and info.price_known and info.chat_compatible and info.context >= min_context):
        return False
    ov = hiveconfig.model_overlay(model)
    if open_only and not ov.get("open_weights", False):
        return False
    return not (ov.get("hive_max_only") and open_only)


def proposer_pool(*, cluster: str, difficulty: float, tier: str, value_usd: float, answer_type: str, input_tokens: int,
                  open_only: bool = True, pinned: list[str] | None = None) -> list[PoolModel]:
    """pinned: models the user chose explicitly (respected, but still filtered for availability and price)."""
    ids = pinned or list(hiveconfig.roles()["proposer"]["pool"])
    out = []
    for mid in dict.fromkeys(ids):
        if not usable(mid, open_only=open_only and not pinned, min_context=input_tokens + 2000):
            continue
        out.append(PoolModel(mid, hiveconfig.family_of(mid), prior_accuracy(mid, cluster, difficulty),
                             proposal_cost(mid, tier, value_usd, difficulty, answer_type, input_tokens), llm.registry.get(mid).tools,
                             bool(hiveconfig.model_overlay(mid).get("open_weights"))))
    return out


def role_model(role: str, *, exclude_families: set[str] | None = None, open_only: bool = False) -> str | None:
    """First usable model of a utility role, optionally from a family not in exclude_families (judge independence)."""
    spec = hiveconfig.roles().get(role) or {}
    ids = [spec.get("primary"), *spec.get("fallbacks", []), *spec.get("pool", [])]
    for mid in [m for m in ids if m]:
        if usable(mid, open_only=open_only) and hiveconfig.family_of(mid) not in (exclude_families or set()):
            return mid
    return None


def solver_order(cluster: str, domain: str, *, open_only: bool) -> list[str]:
    """specs/22 section 3.5: models with labeled accuracy >= 0.75 on the cluster, by accuracy per dollar;
    cold start (no such models): roles.yaml solver_order for the domain, else its default list."""
    orders = hiveconfig.ladder_roles()["solver_order"]
    cold = [m for m in (orders.get(domain) or orders.get("default") or []) if usable(m, open_only=open_only)]
    learned = []
    for mid in dict.fromkeys(cold + list(hiveconfig.roles()["proposer"]["pool"])):
        st = stats.get(mid, cluster)
        if st.n >= MIN_LABELS and st.acc_mean >= 0.75 and usable(mid, open_only=open_only) and st.cost_mean:
            learned.append((st.acc_mean / st.cost_mean, mid))
    return [m for _, m in sorted(learned, reverse=True)] or cold


def specialists(*, open_only: bool) -> list[str]:
    """specs/22 R4: specialist.open for open-only runs, specialist.max otherwise (open list as the fallback)."""
    spec = hiveconfig.ladder_roles()["specialist"]
    ids = list(spec.get("open") or []) if open_only else list(spec.get("max") or []) + list(spec.get("open") or [])
    return [m for m in ids if usable(m, open_only=False)]
