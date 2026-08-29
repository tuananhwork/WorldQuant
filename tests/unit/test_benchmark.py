"""Unit tests for Research Intelligence Benchmark framework."""

from __future__ import annotations

import pytest

from brain_research.benchmark.adapter import (
    BenchmarkBrowserAdapter,
    BudgetExhaustedError,
)
from brain_research.benchmark.agents import RandomSearchAgent
from brain_research.benchmark.landscape import SyntheticAlphaLandscape
from brain_research.benchmark.metrics import BenchmarkMetricsCalculator
from brain_research.benchmark.runner import BenchmarkRunner
from brain_research.domain.models import SimulationRequest


def test_landscape_reproducibility_with_seed() -> None:
    """SyntheticAlphaLandscape produces identical evaluations under fixed seed."""
    landscape1 = SyntheticAlphaLandscape(seed=123)
    landscape2 = SyntheticAlphaLandscape(seed=123)

    expr = "ts_rank(close, 5)"
    eval1 = landscape1.evaluate_expression(expr)
    eval2 = landscape2.evaluate_expression(expr)

    assert eval1.observed_sharpe == eval2.observed_sharpe
    assert eval1.matched_family_id == eval2.matched_family_id
    assert eval1.is_lucky == eval2.is_lucky


def test_landscape_latent_factor_matching_and_luck_collapse() -> None:
    """Landscape models robust alphas, cliffs, and lucky candidates."""
    landscape = SyntheticAlphaLandscape(seed=42)

    eval_rob = landscape.evaluate_expression("ts_rank(close, 5)")
    assert eval_rob.matched_family_id == "REVERSAL_SHORT_TERM"

    eval_cliff = landscape.evaluate_expression("ts_rank(close, 50)")
    assert eval_cliff.matched_family_id == "REVERSAL_SHORT_TERM"
    assert eval_cliff.true_sharpe < eval_rob.true_sharpe

    eval_luck_rob = landscape.evaluate_expression(
        "rank(open)", is_robustness_check=True
    )
    assert eval_luck_rob.observed_sharpe < 1.0


def test_equal_budget_enforcement_by_adapter() -> None:
    """BenchmarkBrowserAdapter strictly enforces budget B."""
    landscape = SyntheticAlphaLandscape(seed=42)
    adapter = BenchmarkBrowserAdapter(landscape, budget=3)

    req = SimulationRequest(
        operation_key="op-1",
        candidate_id="c1",
        expression="rank(close)",
        settings={"truncation": "100"},
    )
    adapter.simulate(req)
    adapter.simulate(req)
    adapter.simulate(req)

    assert adapter.simulation_count == 3
    with pytest.raises(BudgetExhaustedError):
        adapter.simulate(req)


def test_metrics_calculator_and_report_generation() -> None:
    """BenchmarkMetricsCalculator computes research metrics correctly."""
    landscape = SyntheticAlphaLandscape(seed=42)
    agent = RandomSearchAgent()
    result = agent.run(landscape, budget=10)

    calc = BenchmarkMetricsCalculator(landscape)
    report = calc.calculate_metrics(result, seed=42)

    assert report.experiment_budget == 10
    assert report.simulations_conducted <= 10
    assert 0.0 <= report.efficiency_metrics.discovery_efficiency <= 1.0
    assert 0.0 <= report.diversity_metrics.family_coverage_ratio <= 1.0


def test_runner_benchmark_suite_execution() -> None:
    """BenchmarkRunner runs comparison suite and generates markdown report."""
    runner = BenchmarkRunner()
    comparison = runner.run_benchmark_suite(budget=10, seed=42, compare_memory=True)

    assert len(comparison.reports) == 4
    md = comparison.to_markdown()
    assert "# Research Intelligence Benchmark Report" in md
    assert "Random Search Baseline" in md
    assert "Simple Heuristic Search" in md
    assert "Autonomous Research Agent" in md
    assert "Autonomous Agent (Accumulated Memory)" in md
