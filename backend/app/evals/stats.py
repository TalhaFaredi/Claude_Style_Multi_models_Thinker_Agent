"""Statistics for the paper (spec 04 M5, M13; 19 section 7)."""
from __future__ import annotations

import random


def mcnemar(b: int, c: int) -> float:
    """chi2 = (|b - c| - 1)^2 / (b + c); significant at 5% when > 3.841. b: A right and B wrong, c: the opposite."""
    return 0.0 if b + c == 0 else (abs(b - c) - 1) ** 2 / (b + c)


def paired_bootstrap(a: list[bool], b: list[bool], *, n: int = 10_000, seed: int = 11) -> tuple[float, float, float]:
    """Mean accuracy difference a - b and its middle 95% range over n resamples of the same items."""
    if not a or len(a) != len(b):
        return 0.0, 0.0, 0.0
    rng = random.Random(seed)
    k = len(a)
    diffs = []
    for _ in range(n):
        idx = [rng.randrange(k) for _ in range(k)]
        diffs.append(sum(a[i] - b[i] for i in idx) / k)
    diffs.sort()
    return sum(x - y for x, y in zip(a, b)) / k, diffs[int(0.025 * n)], diffs[int(0.975 * n) - 1]


def accuracy_ci(correct: list[bool], *, n: int = 10_000, seed: int = 11) -> tuple[float, float, float]:
    if not correct:
        return 0.0, 0.0, 0.0
    rng = random.Random(seed)
    k = len(correct)
    means = sorted(sum(correct[rng.randrange(k)] for _ in range(k)) / k for _ in range(n))
    return sum(correct) / k, means[int(0.025 * n)], means[int(0.975 * n) - 1]


def cost_per_solved(total_usd: float, n_correct: int) -> float | None:
    return total_usd / n_correct if n_correct else None


def coverage(solved_sets: list[set[str]], n_items: int) -> float:
    """M5: share of items at least one member solved."""
    return len(set().union(*solved_sets)) / n_items if n_items and solved_sets else 0.0


def dominates(a: tuple[float, float], b: tuple[float, float]) -> bool:
    """(accuracy, cost): a dominates b if at least as accurate and as cheap, strictly better in one."""
    return a[0] >= b[0] and a[1] <= b[1] and (a[0] > b[0] or a[1] < b[1])


def pareto_front(points: dict[str, tuple[float, float]]) -> list[str]:
    return [k for k, p in points.items() if not any(dominates(q, p) for j, q in points.items() if j != k)]
