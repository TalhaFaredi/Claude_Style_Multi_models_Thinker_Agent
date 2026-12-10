"""How much a model should think (spec 04 M10, 06 section 4)."""
from __future__ import annotations

import math

from app.core import hiveconfig

# Effort share of max_tokens used by effort-only models (06 section 4 rule 2).
EFFORT_SHARE = {"xhigh": 0.95, "high": 0.80, "medium": 0.50, "low": 0.20, "minimal": 0.10}


def optimal_budget(value_usd: float, accuracy_ceiling: float, tau_q: float, price_out_per_m: float) -> int:
    """M10: b* = tau_q * ln(V*A / (c*tau_q)), 0 when the log is negative. c = price of one output token."""
    c = price_out_per_m / 1e6
    if value_usd <= 0 or accuracy_ceiling <= 0 or tau_q <= 0 or c <= 0:
        return 0
    ratio = value_usd * accuracy_ceiling / (c * tau_q)
    return int(round(tau_q * math.log(ratio))) if ratio > 1 else 0


def tau_for_difficulty(difficulty: float) -> float:
    """Cold-start difficulty scale in tokens (replaced by fitted tau_q per arm and cluster in P11.4)."""
    return 500 + 5500 * max(0.0, min(1.0, difficulty))


def budget_for(tier: str, *, value_usd: float, difficulty: float, price_out_per_m: float,
               fit: tuple[float, float] | None = None) -> int:
    """Reasoning tokens for one call: M10 with a fitted curve when one exists, else the tier default, capped by M10."""
    default = int(hiveconfig.hive().reasoning.default_budget_tokens.get(tier, 0))
    if default == 0:
        return 0
    accuracy, tau_q = fit if fit else (0.9, tau_for_difficulty(difficulty))
    best = optimal_budget(value_usd, accuracy, tau_q, price_out_per_m)
    if fit:
        return best
    # Without a fitted curve, never exceed M10's optimum, and never go below a working minimum.
    return max(512, min(default, best)) if best else 512


def answer_reserve(answer_type: str) -> int:
    reserve = hiveconfig.hive().reasoning.answer_reserve
    if answer_type == "code":
        return reserve["code"]
    if answer_type in ("long_text",):
        return reserve["long_text"]
    if answer_type == "artifact":
        return reserve["document"]
    return reserve["short"]


def effort_for(budget: int, max_tokens: int) -> str:
    """Effort-only models: the effort whose share of max_tokens is closest to the budget."""
    if max_tokens <= 0:
        return "minimal"
    share = budget / max_tokens
    return min(EFFORT_SHARE, key=lambda e: abs(EFFORT_SHARE[e] - share))
