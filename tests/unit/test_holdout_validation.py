"""Unit tests for Holdout Generalization Validation protocol and infrastructure."""

from __future__ import annotations

import pytest

from brain_research.benchmark.adapter import BenchmarkBrowserAdapter
from brain_research.benchmark.agents import (
    FROZEN_STRATEGY_FINGERPRINT,
)
from brain_research.benchmark.landscape import SyntheticAlphaLandscape
from brain_research.benchmark.metrics import (
    calculate_top_k_coverage,
    compute_generalization_gap,
)
from brain_research.benchmark.protocol import PRE_REGISTERED_PROTOCOL
from brain_research.benchmark.runner import BenchmarkRunner, BenchmarkSuite
from brain_research.benchmark.scenarios import (
    BenchmarkPartition,
    get_holdout_scenarios,
    get_scenario,
)
from brain_research.domain.models import SimulationRequest


def test_benchmark_suite_partition_enforcement() -> None:
    """BenchmarkSuite isolates partitions and rejects accidental mixing."""
    dev_suite = BenchmarkSuite(partition=BenchmarkPartition.DEVELOPMENT)
    assert len(dev_suite.scenarios) == 8
    assert all(
        s.partition == BenchmarkPartition.DEVELOPMENT for s in dev_suite.scenarios
    )

    hold_suite = BenchmarkSuite(partition=BenchmarkPartition.HOLDOUT)
    assert len(hold_suite.scenarios) == 9
    assert all(s.partition == BenchmarkPartition.HOLDOUT for s in hold_suite.scenarios)

    # Attempting to add a holdout scenario into a development suite raises ValueError
    hold_scen = get_scenario("DELAYED_SIGNAL_EMERGENCE")
    with pytest.raises(ValueError, match="Partition mismatch"):
        BenchmarkSuite(partition=BenchmarkPartition.DEVELOPMENT, scenarios=[hold_scen])


def test_structurally_distinct_holdout_scenarios_metadata() -> None:
    """All 9 holdout scenarios populate required structural metadata fields."""
    hold_scenarios = get_holdout_scenarios(seed=42)
    assert len(hold_scenarios) == 9

    for scen in hold_scenarios:
        assert scen.partition == BenchmarkPartition.HOLDOUT
        assert len(scen.structural_challenge) > 10
        assert len(scen.latent_evaluation_logic) > 10
        assert len(scen.observable_outputs) > 5
        assert len(scen.hidden_logic) > 5
        assert len(scen.difference_from_development) > 10
        top_opps = scen.get_top_oracle_opportunities(k=5)
        assert isinstance(top_opps, list)
        assert len(top_opps) >= 1


def test_holdout_information_firewall() -> None:
    """BenchmarkBrowserAdapter conceals latent hidden details from strategy interfaces."""
    landscape = SyntheticAlphaLandscape(seed=42, scenario="DELAYED_SIGNAL_EMERGENCE")
    adapter = BenchmarkBrowserAdapter(landscape, budget=5)

    req = SimulationRequest(
        operation_key="op-firewall",
        candidate_id="c1",
        expression="rank(open)",
        settings={"truncation": "100"},
    )
    res = adapter.simulate(req)

    # Standard observable outputs are accessible
    assert "sharpe" in res.metrics
    assert "turnover" in res.metrics

    # Latent hidden properties are not exposed on SimulationResult
    assert not hasattr(res, "true_sharpe")
    assert not hasattr(res, "matched_family_id")
    assert not hasattr(res, "failure_reasons")
    assert not hasattr(res, "oracle_alpha")


def test_pre_registered_protocol_freeze() -> None:
    """Pre-registered protocol defines frozen fingerprints, seeds, budgets, and metrics."""
    assert PRE_REGISTERED_PROTOCOL.strategy_fingerprint == FROZEN_STRATEGY_FINGERPRINT
    assert len(PRE_REGISTERED_PROTOCOL.seeds) == 10
    assert PRE_REGISTERED_PROTOCOL.budgets == [10, 15, 30, 50, 100]
    assert len(PRE_REGISTERED_PROTOCOL.development_scenarios) == 8
    assert len(PRE_REGISTERED_PROTOCOL.holdout_scenarios) == 9


def test_top_k_opportunity_coverage() -> None:
    """TopKOpportunityCoverage correctly calculates coverage across oracle targets."""
    scen = get_scenario("DELAYED_SIGNAL_EMERGENCE")
    oracle_opps = scen.get_top_oracle_opportunities(k=5)

    discoveries = [
        {"expression": "group_neutralize(ts_decay_linear(rank(open), 10), subindustry)"}
    ]

    cov = calculate_top_k_coverage(discoveries, oracle_opps, k=5)
    assert cov.k == 5
    assert cov.top1_coverage == 1.0
    assert cov.unique_opportunities_discovered >= 1


def test_generalization_gap_calculation() -> None:
    """GeneralizationGap calculates absolute and percentage gaps correctly."""
    gap = compute_generalization_gap(
        dev_mean=5.2, holdout_mean=4.9, metric_name="robust_discoveries"
    )
    assert gap.metric_name == "robust_discoveries"
    assert gap.development_mean == 5.2
    assert gap.holdout_mean == 4.9
    assert gap.absolute_gap == 0.3
    assert gap.percentage_gap == -5.77


@pytest.mark.slow
def test_memory_counterfactual_evaluation_3_branches() -> None:
    """Counterfactual memory evaluation executes Branch A, B, and C cleanly."""
    runner = BenchmarkRunner()
    report = runner.run_memory_counterfactual_evaluation(
        scenario_id="MOMENTUM_FRIENDLY", seed=42, budget=10
    )
    assert report.strategy_name == "Autonomous Research Agent"
    assert (
        report.positive_contributions
        + report.negative_contributions
        + report.neutral_contributions
        >= 1
    )
    assert isinstance(report.details, list)
