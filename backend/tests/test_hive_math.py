"""The worked examples of spec 04 (M1-M13) must be reproduced exactly by the code that implements them."""
from __future__ import annotations

import math

import pytest

from app.engine.stopping import p_leader_beats_second
from app.engine.verifiers.fusion import fuse_example
from app.evals import stats
from app.llm import pricing, reasoning
from app.router.correlations import effective_voters, rho
from app.router.coverage import select_team_from_stats
from app.engine.state import Arm


def test_m1_call_cost_with_cache():
    cost = pricing.call_cost(0.15, 0.60, uncached=2000, cached=18000, output=1500, read_mult=0.1)
    assert cost == pytest.approx(0.00147)
    no_cache = pricing.call_cost(0.15, 0.60, uncached=20000, output=1500)
    assert no_cache == pytest.approx(0.0039)
    assert 1 - cost / no_cache == pytest.approx(0.62, abs=0.005)


def test_m2_fanout_saving():
    assert pricing.fanout_tokens(20000, 500, 5) == (30500, 102500)
    assert pricing.fanout_saving(20000, 500, 5) == pytest.approx(0.702, abs=0.001)
    assert pricing.fanout_saving(20000, 500, 5, write_mult=1.25) == pytest.approx(0.654, abs=0.001)


def test_m3_majority_vote():
    p = 0.7
    assert p**3 + 3 * p**2 * (1 - p) == pytest.approx(0.784)
    five = sum(math.comb(5, k) * p**k * (1 - p) ** (5 - k) for k in range(3, 6))
    assert five == pytest.approx(0.837, abs=0.001)


def test_m4_correlation_and_effective_voters():
    assert effective_voters(5, 0.6) == pytest.approx(1.47, abs=0.01)
    assert effective_voters(5, 0.25) == pytest.approx(2.5)
    assert rho(0.30, 0.35, 0.20) == pytest.approx(0.43, abs=0.005)


def test_m5_coverage():
    cov = 1 - 0.6 * 0.65 * 0.7
    assert cov == pytest.approx(0.727, abs=0.001)
    assert stats.coverage([{"a", "b"}, {"b", "c"}], 4) == 0.75


def test_m6_verifier_fusion_example():
    p = fuse_example(0.5, [("pass", 0.95, 0.10), ("fail", 0.80, 0.40)], kappa=0.7)
    assert p == pytest.approx(0.69, abs=0.005)
    assert fuse_example(0.5, [("pass", 0.95, 0.10), ("fail", 0.80, 0.40)], kappa=1.0) == pytest.approx(0.760, abs=0.001)


@pytest.mark.parametrize("a,b,expected", [(2, 0, 0.875), (3, 0, 0.938), (3, 1, 0.813), (4, 1, 0.891), (5, 1, 0.938), (5, 2, 0.855), (6, 2, 0.910)])
def test_m7_stop_table(a, b, expected):
    assert p_leader_beats_second(a, b) == pytest.approx(expected, abs=0.001)


def test_m7_weighted_votes_use_incomplete_beta():
    assert p_leader_beats_second(3.0, 0.0) == pytest.approx(p_leader_beats_second(3, 0))
    assert 0.875 < p_leader_beats_second(2.5, 0.0) < 0.938


def test_m8_value_of_computation_picks_unit_tests():
    V, actions = 0.20, {"tests": (0.08, 0.0005), "model": (0.03, 0.004), "referee": (0.10, 0.08)}
    net = {k: dp * V - c for k, (dp, c) in actions.items()}
    assert net["tests"] == pytest.approx(0.0155)
    assert max(net, key=net.get) == "tests"
    assert net["referee"] < 0


def test_m8_default_gains_match_example():
    from app.engine.voc import DEFAULT_GAIN
    P = 0.80
    assert DEFAULT_GAIN["exec_math"] * (1 - P) == pytest.approx(0.08)
    assert DEFAULT_GAIN["propose"] * (1 - P) == pytest.approx(0.03)
    assert DEFAULT_GAIN["referee"] * (1 - P) == pytest.approx(0.10)


def test_m9_coverage_greedy_team():
    ids = [f"q{i}" for i in range(200)]
    A = set(ids[:120])                         # 60%
    B = set(ids[40:150])                       # 110 solved, A or B = 150
    C = set(ids[20:110]) | set(ids[150:160])   # 100 solved, A or B or C = 160
    D = set(ids[:100]) | {ids[160]}            # adds 1 point
    arms = [(Arm(model="A"), 0.60, 0.002, A), (Arm(model="B"), 0.55, 0.004, B), (Arm(model="C"), 0.50, 0.006, C),
            (Arm(model="D"), 0.505, 0.010, D)]
    team = select_team_from_stats("math", arms, V=0.20, k_max=5, n_dev=200, delta=1.0)
    assert [a.model for a in team] == ["A", "B", "C"]


def test_m9_quality_guard_excludes_weak_models():
    ids = [f"q{i}" for i in range(100)]
    arms = [(Arm(model="strong"), 0.80, 0.001, set(ids[:80])), (Arm(model="weak"), 0.40, 0.0001, set(ids[60:100]))]
    team = select_team_from_stats("math", arms, V=1.0, k_max=3, n_dev=100, delta=0.05)
    assert [a.model for a in team] == ["strong"]


@pytest.mark.parametrize("tau,pout,expected", [(4000, 0.60, 17270), (500, 0.60, 3200), (4000, 10.0, 6016)])
def test_m10_reasoning_budget(tau, pout, expected):
    assert reasoning.optimal_budget(0.20, 0.9, tau, pout) == pytest.approx(expected, rel=0.01)


def test_m10_zero_when_not_worth_it():
    assert reasoning.optimal_budget(0.0001, 0.9, 4000, 10.0) == 0


def test_m13_mcnemar_and_cost_per_solved():
    assert stats.mcnemar(30, 15) == pytest.approx(4.36, abs=0.01)
    assert stats.cost_per_solved(0.05 * 100, 70) == pytest.approx(0.071, abs=0.001)
    assert stats.cost_per_solved(0.03 * 100, 74) == pytest.approx(0.041, abs=0.001)


def test_pareto_dominance():
    pts = {"hive": (0.74, 0.03), "x": (0.70, 0.05), "cheap": (0.40, 0.001)}
    assert stats.dominates(pts["hive"], pts["x"])
    assert sorted(stats.pareto_front(pts)) == ["cheap", "hive"]


def test_paired_bootstrap_is_reproducible():
    a = [True] * 30 + [False] * 10
    b = [True] * 20 + [False] * 20
    assert stats.paired_bootstrap(a, b, n=2000, seed=3) == stats.paired_bootstrap(a, b, n=2000, seed=3)
    diff, lo, hi = stats.paired_bootstrap(a, b, n=2000, seed=3)
    assert diff == pytest.approx(0.25) and lo <= diff <= hi
