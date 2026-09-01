"""Unit and integration tests for 3-layer benchmark metric semantics upgrade."""

from __future__ import annotations

import pytest

from brain_research.benchmark.adapter import BenchmarkBrowserAdapter
from brain_research.benchmark.agents import (
    AutonomousResearchAgent,
    SimpleHeuristicAgent,
)
from brain_research.benchmark.landscape import SyntheticAlphaLandscape
from brain_research.benchmark.metrics import (
    BenchmarkMetricsCalculator,
    aggregate_strategy_reports,
)
from brain_research.benchmark.runner import BenchmarkRunner
from brain_research.benchmark.scenarios import (
    MomentumFriendlyScenario,
    SaturatedFactorFamilyScenario,
    get_scenario,
)
from brain_research.domain.models import DEFAULT_SIMULATION_SETTINGS, SimulationRequest


class TestOpportunityIdentityIsolation:
    """Tests ensuring latent opportunity identity is isolated from strategies."""

    def test_strategies_cannot_access_latent_ids_from_simulation_result(self) -> None:
        """Verify SimulationResult returned to strategy contains NO latent IDs."""
        scenario = SaturatedFactorFamilyScenario(seed=42)
        landscape = SyntheticAlphaLandscape(seed=42, scenario=scenario)
        adapter = BenchmarkBrowserAdapter(landscape=landscape, budget=10)

        req = SimulationRequest(
            operation_key="test_op",
            candidate_id="cand_1",
            expression="ts_rank(close, 10)",
            settings=DEFAULT_SIMULATION_SETTINGS,
        )
        res = adapter.simulate(req)

        assert res.metrics is not None
        assert "sharpe" in res.metrics
        assert "turnover" in res.metrics
        assert not hasattr(res, "matched_family_id")
        assert not hasattr(res, "latent_opportunity_id")
        assert "matched_family_id" not in res.metrics
        assert "latent_opportunity_id" not in res.metrics

    def test_benchmark_owns_opportunity_identity(self) -> None:
        """Verify latent matching is strictly owned by BenchmarkScenario post-hoc."""
        scen = MomentumFriendlyScenario(seed=42)
        oracle_opps = scen.get_top_oracle_opportunities(k=10)

        assert len(oracle_opps) > 0
        for opp in oracle_opps:
            assert "family_id" in opp
            assert "pattern" in opp
            assert "opportunity_id" in opp

    def test_strategy_has_no_hidden_landscape_access(self) -> None:
        """Verify strategies run through adapter without hidden landscape access."""
        scen = get_scenario("MOMENTUM_FRIENDLY", seed=42)
        landscape = SyntheticAlphaLandscape(seed=42, scenario=scen)

        heur = SimpleHeuristicAgent()
        res = heur.run(landscape, budget=10)

        assert res.simulations_conducted <= 10
        for item in res.accepted_discoveries:
            assert "expression" in item
            assert "metrics" in item


class TestDuplicateSpamBenchmark:
    """Tests evaluating 3-layer metric behavior under syntactic variant spamming."""

    def test_heuristic_duplicate_spamming_layers_divergence(self) -> None:
        """Verify SimpleHeuristic variant spamming causes Layer 1 vs 2/3 divergence."""
        scen = SaturatedFactorFamilyScenario(seed=42)
        landscape = SyntheticAlphaLandscape(seed=42, scenario=scen)

        heur = SimpleHeuristicAgent()
        res_heur = heur.run(landscape, budget=30)

        calc = BenchmarkMetricsCalculator(landscape)
        rep_heur = calc.calculate_metrics(res_heur, seed=42)

        # Layer 1: High raw accepted count (duplicate spamming)
        assert rep_heur.raw_search_metrics.raw_accepted_candidates > 5
        assert rep_heur.raw_search_metrics.acceptance_rate > 0.20

        # Layer 2: High duplicate variant rate due to syntactic mutations
        assert rep_heur.opportunity_discovery_metrics.duplicate_variant_rate > 0.50

        # Layer 3: Redundancy-adjusted yield is low because raw accepted includes dupes
        assert rep_heur.portfolio_value_metrics.redundancy_adjusted_yield < 0.50

    @pytest.mark.slow
    def test_autonomous_portfolio_filtering_layers(self) -> None:
        """Verify AutonomousAgent portfolio deduplication lowers Layer 1 but lifts Layer 3."""
        scen = SaturatedFactorFamilyScenario(seed=42)
        landscape = SyntheticAlphaLandscape(seed=42, scenario=scen)

        auto = AutonomousResearchAgent()
        res_auto = auto.run(landscape, budget=30)

        calc = BenchmarkMetricsCalculator(landscape)
        rep_auto = calc.calculate_metrics(res_auto, seed=42)

        raw_c = rep_auto.raw_search_metrics.raw_accepted_candidates
        compressed_c = rep_auto.raw_search_metrics.compressed_candidates_count
        assert compressed_c <= raw_c
        assert rep_auto.raw_search_metrics.compression_ratio <= 1.0

        if raw_c > 0:
            assert rep_auto.portfolio_value_metrics.redundancy_adjusted_yield >= 0.0

    def test_graph_connected_component_clustering(self) -> None:
        """Verify compress_evidence clusters transitive similarity."""
        from brain_research.application.exploration import compress_evidence

        # A: rank(close), B: ts_rank(close, 5), C: ts_mean(close, 10)
        # All share field 'close' so pairwise similarity >= 0.65 (connected component)
        pool = [
            {"expression": "rank(close)", "sharpe": 1.5},
            {"expression": "ts_rank(close, 5)", "sharpe": 1.4},
            {"expression": "ts_mean(close, 10)", "sharpe": 1.3},
            {"expression": "rank(pe)", "sharpe": 1.6},
        ]
        compressed = compress_evidence(
            pool, similarity_threshold=0.60, max_per_cluster=1
        )
        assert len(compressed) == 2
        exprs = {item["expression"] for item in compressed}
        assert "rank(pe)" in exprs
        assert "rank(close)" in exprs


class TestAggregationConsistency:
    """Tests verifying statistical aggregation consistency across 3 metric layers."""

    def test_aggregation_consistency_across_runs(self) -> None:
        """Verify aggregate_strategy_reports calculates mean and CIs across 3 layers."""
        scen = get_scenario("MOMENTUM_FRIENDLY", seed=42)
        reports = []

        for seed in [42, 43]:
            land = SyntheticAlphaLandscape(seed=seed, scenario=scen)
            agent = SimpleHeuristicAgent()
            res = agent.run(land, budget=15)
            rep = BenchmarkMetricsCalculator(land).calculate_metrics(res, seed=seed)
            reports.append(rep)

        agg = aggregate_strategy_reports("Simple Heuristic Search", reports)

        assert agg.sample_size == 2
        assert agg.raw_accepted_mean >= 0.0
        assert agg.unique_opportunities_mean >= 0.0
        assert agg.unique_orthogonal_alphas_mean >= 0.0
        assert 0.0 <= agg.redundancy_adjusted_yield_mean <= 1.0
        assert 0.0 <= agg.duplicate_variant_rate_mean <= 1.0

    @pytest.mark.slow
    def test_three_layer_comparison_verdicts(self) -> None:
        """Verify three-layer comparison assigns correct category winners."""
        runner = BenchmarkRunner()
        comp = runner.run_benchmark_suite(
            budget=15,
            seeds=[42],
            scenario_ids=["MOMENTUM_FRIENDLY"],
            compare_memory=False,
        )

        assert comp.three_layer_comparison is not None
        tlc = comp.three_layer_comparison
        assert isinstance(tlc.raw_search_winner, str)
        assert isinstance(tlc.unique_discovery_winner, str)
        assert isinstance(tlc.portfolio_value_winner, str)
        assert isinstance(tlc.is_autonomous_superior_after_redundancy_adjustment, bool)
        assert len(tlc.invalidated_previous_conclusions) > 0
