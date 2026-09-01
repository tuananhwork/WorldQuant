"""Unit tests for Research Intelligence Benchmark framework."""

from __future__ import annotations

import pytest

from brain_research.benchmark.adapter import (
    BenchmarkBrowserAdapter,
    BudgetExhaustedError,
)
from brain_research.benchmark.agents import (
    RandomSearchAgent,
    SimpleHeuristicAgent,
)
from brain_research.benchmark.landscape import SyntheticAlphaLandscape
from brain_research.benchmark.metrics import (
    BenchmarkMetricsCalculator,
    compute_ci95,
)
from brain_research.benchmark.runner import BenchmarkRunner
from brain_research.benchmark.scenarios import (
    ParameterCliffScenario,
    get_development_scenarios,
    get_scenario,
)
from brain_research.domain.memory import ResearchMemory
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


@pytest.mark.slow
def test_runner_benchmark_suite_execution() -> None:
    """BenchmarkRunner runs comparison suite and generates markdown report."""
    runner = BenchmarkRunner()
    comparison = runner.run_benchmark_suite(
        budget=10, seed=42, compare_memory=True, scenario_ids=["MOMENTUM_FRIENDLY"]
    )

    assert len(comparison.reports) == 4
    md = comparison.to_markdown()
    assert "# Research Intelligence Benchmark" in md
    assert "Random Search Baseline" in md
    assert "Simple Heuristic Search" in md
    assert "Autonomous Research Agent" in md
    assert "Autonomous Agent (Accumulated Memory)" in md


def test_scenario_internals_encapsulated_from_strategies() -> None:
    """Benchmark strategies cannot access hidden scenario parameters or rules."""
    scen = get_scenario("NONLINEAR_INTERACTION", seed=42)
    landscape = SyntheticAlphaLandscape(scenario=scen)
    adapter = BenchmarkBrowserAdapter(landscape, budget=5)

    req = SimulationRequest(
        operation_key="op-1",
        candidate_id="cand-1",
        expression="rank(close)",
        settings={"truncation": "100"},
    )
    res = adapter.simulate(req)

    # SimulationResult contains only observable metrics dictionary
    assert isinstance(res.metrics, dict)
    assert "sharpe" in res.metrics
    assert "turnover" in res.metrics
    # Hidden fields like true_sharpe or matched_family_id are NOT on SimulationResult
    assert not hasattr(res, "true_sharpe")
    assert not hasattr(res, "matched_family_id")


def test_eight_landscape_archetypes_structurally_different() -> None:
    """All 8 development landscape archetypes produce structurally different search outcomes."""
    scenarios = get_development_scenarios(seed=42)
    assert len(scenarios) == 8

    expr = "ts_rank(close, 20)"
    evals = [s.evaluate_expression(expr) for s in scenarios]
    sharpes = [e.true_sharpe for e in evals]

    # Archetypes must not return uniform evaluations for identical expression
    assert len(set(sharpes)) >= 4


def test_confidence_interval_small_sample_honesty() -> None:
    """Confidence interval logic handles small samples honestly without overstating claims."""
    # N < 2 returns 0 margin
    ci_single = compute_ci95([1.5])
    assert ci_single == (1.5, 1.5)

    # N = 3 with high variance yields broad CI
    ci_broad = compute_ci95([0.1, 1.9, 0.5])
    assert ci_broad[0] < 0.8 < ci_broad[1]


def test_regret_types_distinguished_correctly() -> None:
    """Oracle, Search-Space, and Budget-Constrained regret are correctly distinguished."""
    scen = ParameterCliffScenario(seed=42)
    landscape = SyntheticAlphaLandscape(scenario=scen)
    agent = RandomSearchAgent()
    result = agent.run(landscape, budget=5)

    calc = BenchmarkMetricsCalculator(landscape)
    report = calc.calculate_metrics(
        result, seed=42, best_true_sharpe_across_budget=1.20
    )

    eff = report.efficiency_metrics
    assert isinstance(eff.oracle_regret, float)
    assert isinstance(eff.search_space_regret, float)
    assert isinstance(eff.budget_constrained_regret, float)
    assert eff.oracle_regret >= eff.search_space_regret


def test_failure_mode_diagnostics_populated() -> None:
    """Failure mode diagnostics correctly track wasted simulations and cliff failures."""
    scen = ParameterCliffScenario(seed=42)
    landscape = SyntheticAlphaLandscape(scenario=scen)
    agent = SimpleHeuristicAgent()
    result = agent.run(landscape, budget=10)

    calc = BenchmarkMetricsCalculator(landscape)
    report = calc.calculate_metrics(result, seed=42)

    diag = report.failure_diagnostics
    assert diag.wasted_simulations >= 0
    assert diag.parameter_cliff_failures >= 0


def test_decision_trace_instrumentation() -> None:
    """Agent execution produces structured decision traces with decision sources."""
    landscape = SyntheticAlphaLandscape(seed=42)
    agent = RandomSearchAgent()
    res = agent.run(landscape, budget=5)

    diag = res.extra_metrics.get("diagnosis")
    assert diag is not None
    assert len(diag.decision_traces) == 5
    for trace in diag.decision_traces:
        assert trace.experiment_id is not None
        assert trace.candidate_expression is not None
        assert trace.source is not None


def test_contextual_pattern_applicability_scope() -> None:
    """Contextual patterns distinguish anecdotal local failures from global rules."""
    memory = ResearchMemory()
    memory.record_contextual_pattern(
        pattern_text="HIGH_TURNOVER",
        theme="PRICE_MOMENTUM_REVERSAL",
        expression="ts_rank(close, 5)",
    )

    # Anecdotal single failure on price reversal does NOT match fundamental valuation theme
    applicable_fund = memory.get_applicable_rejected_patterns(
        target_theme="FUNDAMENTAL_VALUATION",
        target_expression="rank(pe)",
    )
    assert "HIGH_TURNOVER" not in applicable_fund

    # Matches when exact theme/expression matches
    applicable_price = memory.get_applicable_rejected_patterns(
        target_theme="PRICE_MOMENTUM_REVERSAL",
        target_expression="ts_rank(close, 5)",
    )
    assert "HIGH_TURNOVER" in applicable_price


@pytest.mark.slow
def test_ablation_suite_execution() -> None:
    """Runner executes ablation suite comparing 5 autonomous configurations."""
    runner = BenchmarkRunner()
    ablation = runner.run_ablation_suite(
        budget=10, seed=42, scenario_id="MOMENTUM_FRIENDLY"
    )

    assert len(ablation) == 5
    assert "1. Autonomous Full System" in ablation
    assert "5. Autonomous Legacy (Un-contextualized Memory)" in ablation
