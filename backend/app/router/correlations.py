"""Error correlation between models and effective number of voters (spec 04 M4)."""
from __future__ import annotations

import math


def rho(e_i: float, e_j: float, both_wrong: float) -> float:
    """rho_ij = (P(both wrong) - e_i e_j) / sqrt(e_i(1-e_i) e_j(1-e_j))."""
    den = math.sqrt(e_i * (1 - e_i) * e_j * (1 - e_j))
    return 0.0 if den == 0 else (both_wrong - e_i * e_j) / den


def rho_from_outcomes(wrong_a: list[bool], wrong_b: list[bool]) -> float:
    n = len(wrong_a)
    if n == 0 or n != len(wrong_b):
        return 0.0
    e_a, e_b = sum(wrong_a) / n, sum(wrong_b) / n
    both = sum(a and b for a, b in zip(wrong_a, wrong_b)) / n
    return rho(e_a, e_b, both)


def effective_voters(n: int, rho_value: float) -> float:
    """n_eff = n / (1 + (n - 1) rho)."""
    return n / (1 + (n - 1) * rho_value)
