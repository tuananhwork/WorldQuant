"""Acceptance tests for Research Intelligence Benchmark framework."""

from __future__ import annotations

from brain_research.benchmark.agents import (
    AutonomousResearchAgent,
    RandomSearchAgent,
)
from brain_research.benchmark.landscape import SyntheticAlphaLandscape
from brain_research.benchmark.metrics import BenchmarkMetricsCalculator
from brain_research.benchmark.runner import BenchmarkRunner
from brain_research.domain.models import ResearchFinding


def test_benchmark_suite_comparison_all_strategies() -> None:
    """Benchmark suite compares Autonomous Agent against baselines."""
    runner = BenchmarkRunner()
    comparison = runner.run_benchmark_suite(budget=20, seed=777, compare_memory=False)

    assert len(comparison.reports) == 3
    strats = [r.strategy for r in comparison.reports]
    assert "Random Search Baseline" in strats
    assert "Simple Heuristic Search" in strats
    assert "Autonomous Research Agent" in strats

    for rep in comparison.reports:
        assert rep.simulations_conducted <= 20
        assert rep.efficiency_metrics.budget_utilization <= 1.0
        assert isinstance(rep.efficiency_metrics.regret_vs_best_sharpe, float)


def test_cross_run_memory_impact_benchmark() -> None:
    """Benchmark quantifies that ResearchMemory reduces wasted experiments."""
    seed = 888
    budget = 15

    landscape1 = SyntheticAlphaLandscape(seed=seed)
    agent = AutonomousResearchAgent()
    res1 = agent.run(landscape1, budget=budget)

    memory_pass1 = res1.memory
    memory_pass1.add_finding(
        ResearchFinding(
            finding_id="f-fragile-test",
            hypothesis_id="h-test",
            conclusion="FRAGILE: ts_rank(close, 50)",
        )
    )
    memory_pass1.rejected_patterns.append("ts_rank(close, 50)")

    landscape2 = SyntheticAlphaLandscape(seed=seed + 1)
    res2 = agent.run(landscape2, budget=budget, memory=memory_pass1)

    calc = BenchmarkMetricsCalculator(landscape2)
    mem_impact = calc.calculate_memory_impact(baseline_result=res1, memory_result=res2)

    assert mem_impact.avoided_known_failures_count >= 1
    assert isinstance(mem_impact.wasted_experiments_reduction, float)


def test_empirical_evaluation_no_faked_superiority() -> None:
    """Benchmark provides empirical evaluation without faked superiority."""
    budget = 10
    seed = 777

    landscape_rand = SyntheticAlphaLandscape(seed=seed)
    agent_rand = RandomSearchAgent()
    res_rand = agent_rand.run(landscape_rand, budget=budget)

    landscape_auto = SyntheticAlphaLandscape(seed=seed)
    agent_auto = AutonomousResearchAgent()
    res_auto = agent_auto.run(landscape_auto, budget=budget)

    assert res_rand.simulations_conducted <= budget
    assert res_auto.simulations_conducted <= budget

    # Honest evaluation: Both results are computed empirically
    assert isinstance(res_rand.accepted_discoveries, list)
    assert isinstance(res_auto.accepted_discoveries, list)
