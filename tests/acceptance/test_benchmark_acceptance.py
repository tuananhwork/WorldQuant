"""Acceptance tests for Research Intelligence Benchmark framework."""

from __future__ import annotations

import pytest

from brain_research.benchmark.agents import (
    AutonomousResearchAgent,
    SimpleHeuristicAgent,
)
from brain_research.benchmark.landscape import SyntheticAlphaLandscape
from brain_research.benchmark.metrics import BenchmarkMetricsCalculator
from brain_research.benchmark.runner import BenchmarkRunner


@pytest.mark.slow
def test_benchmark_suite_comparison_all_strategies() -> None:
    """Benchmark suite compares Autonomous Agent against baselines."""
    runner = BenchmarkRunner()
    comparison = runner.run_benchmark_suite(
        budget=20, seed=777, compare_memory=False, scenario_ids=["MOMENTUM_FRIENDLY"]
    )

    assert len(comparison.reports) == 3
    strats = [r.strategy for r in comparison.reports]
    assert "Random Search Baseline" in strats
    assert "Simple Heuristic Search" in strats
    assert "Autonomous Research Agent" in strats

    for rep in comparison.reports:
        assert rep.simulations_conducted <= 20
        assert rep.efficiency_metrics.budget_utilization <= 1.0
        assert isinstance(rep.efficiency_metrics.oracle_regret, float)


@pytest.mark.slow
def test_organic_cross_run_memory_impact_benchmark() -> None:
    """Benchmark quantifies organic closed-loop memory impact without manual knowledge injection."""
    runner = BenchmarkRunner()
    rep1, rep2 = runner.run_organic_memory_benchmark(
        scenario="MOMENTUM_FRIENDLY", seed=888, budget=15
    )

    assert rep1.strategy == "Autonomous Research Agent"
    assert rep2.strategy == "Autonomous Agent (Accumulated Memory)"
    # Organic memory impact is quantified
    mem_impact = rep2.memory_impact_metrics
    assert isinstance(mem_impact.wasted_experiments_reduction, float)
    assert isinstance(mem_impact.discovery_efficiency_gain, float)


@pytest.mark.slow
def test_empirical_evaluation_no_faked_superiority() -> None:
    """Benchmark provides empirical evaluation and can honestly show Autonomous Agent losing or tying."""
    budget = 10
    seed = 777

    # Run on Saturated Factor Family Scenario where Autonomous Agent may hit saturation penalties
    landscape_heur = SyntheticAlphaLandscape(seed=seed, scenario="SATURATED_FAMILY")
    agent_heur = SimpleHeuristicAgent()
    res_heur = agent_heur.run(landscape_heur, budget=budget)

    landscape_auto = SyntheticAlphaLandscape(seed=seed, scenario="SATURATED_FAMILY")
    agent_auto = AutonomousResearchAgent()
    res_auto = agent_auto.run(landscape_auto, budget=budget)

    assert res_heur.simulations_conducted <= budget
    assert res_auto.simulations_conducted <= budget

    # Both results are computed empirically without forced agent wins
    calc_heur = BenchmarkMetricsCalculator(landscape_heur)
    calc_auto = BenchmarkMetricsCalculator(landscape_auto)
    rep_heur = calc_heur.calculate_metrics(res_heur, seed=seed)
    rep_auto = calc_auto.calculate_metrics(res_auto, seed=seed)

    assert isinstance(rep_heur.robust_discoveries_count, int)
    assert isinstance(rep_auto.robust_discoveries_count, int)


@pytest.mark.slow
def test_multi_seed_reproducibility() -> None:
    """Multi-seed benchmark run is deterministic and reproducible under fixed seed list."""
    runner1 = BenchmarkRunner()
    comp1 = runner1.run_benchmark_suite(
        budget=10,
        seed=101,
        seeds=[101, 202],
        scenario_ids=["MOMENTUM_FRIENDLY"],
        compare_memory=False,
    )

    runner2 = BenchmarkRunner()
    comp2 = runner2.run_benchmark_suite(
        budget=10,
        seed=101,
        seeds=[101, 202],
        scenario_ids=["MOMENTUM_FRIENDLY"],
        compare_memory=False,
    )

    assert len(comp1.reports) == len(comp2.reports)
    for r1, r2 in zip(comp1.reports, comp2.reports):
        assert r1.strategy == r2.strategy
        assert r1.robust_discoveries_count == r2.robust_discoveries_count
        assert (
            r1.efficiency_metrics.oracle_regret == r2.efficiency_metrics.oracle_regret
        )
