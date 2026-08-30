"""Unit tests for Phase 1 Leakage Elimination & Blind Dynamic Scenario Foundation."""

from __future__ import annotations

from brain_research.benchmark.adapter import BenchmarkBrowserAdapter
from brain_research.benchmark.agents import AutonomousResearchAgent, RandomSearchAgent
from brain_research.benchmark.landscape import SyntheticAlphaLandscape
from brain_research.benchmark.scenarios import DynamicRandomizedScenario
from brain_research.domain.alpha import BrainCatalog, CatalogField, CatalogOperator
from brain_research.domain.models import DEFAULT_SIMULATION_SETTINGS, SimulationRequest


class TestPhase1LeakageElimination:
    """Test suite verifying leakage elimination and blind scenario foundation."""

    def test_same_seed_produces_identical_dynamic_scenario(self) -> None:
        """Verify identical seeds yield identical latent scenarios."""
        scen1 = DynamicRandomizedScenario(seed=42)
        scen2 = DynamicRandomizedScenario(seed=42)

        expr = "ts_rank(close, 10)"
        ev1 = scen1.evaluate_expression(expr)
        ev2 = scen2.evaluate_expression(expr)

        assert ev1.observed_sharpe == ev2.observed_sharpe
        assert ev1.true_sharpe == ev2.true_sharpe
        assert ev1.is_lucky == ev2.is_lucky
        assert ev1.matched_family_id == ev2.matched_family_id

    def test_different_seeds_produce_distinct_landscapes(self) -> None:
        """Verify different seeds randomize field relevance, operators, and parameters."""
        scen_a = DynamicRandomizedScenario(seed=42)
        scen_b = DynamicRandomizedScenario(seed=999)

        expr = "ts_rank(close, 10)"
        ev_a = scen_a.evaluate_expression(expr)
        ev_b = scen_b.evaluate_expression(expr)

        diff_found = (
            ev_a.true_sharpe != ev_b.true_sharpe
            or ev_a.observed_sharpe != ev_b.observed_sharpe
            or scen_a._primary_field != scen_b._primary_field
            or scen_a._optimal_operator != scen_b._optimal_operator
        )
        assert diff_found

    def test_agent_has_no_access_to_hidden_scenario_metadata(self) -> None:
        """Verify SimulationResult returned to strategies conceals hidden ground truth."""
        scen = DynamicRandomizedScenario(seed=777)
        landscape = SyntheticAlphaLandscape(seed=777, scenario=scen)
        adapter = BenchmarkBrowserAdapter(landscape=landscape, budget=5)

        req = SimulationRequest(
            operation_key="op1",
            candidate_id="cand1",
            expression="ts_rank(close, 5)",
            settings=DEFAULT_SIMULATION_SETTINGS,
        )
        sim_res = adapter.simulate(req)

        assert sim_res.metrics is not None
        assert "sharpe" in sim_res.metrics
        assert "turnover" in sim_res.metrics
        assert "true_sharpe" not in sim_res.metrics

        sim_record = adapter.simulation_history[-1]
        assert "evaluation" not in sim_record

    def test_randomized_catalog_field_names_handled_dynamically(self) -> None:
        """Verify custom catalog with obfuscated field names runs without hardcoded field crashes."""
        custom_catalog = BrainCatalog(
            catalog_version="v1-custom",
            fields=[
                CatalogField(name="factor_alpha_x", category="price"),
                CatalogField(name="factor_beta_y", category="fundamental"),
            ],
            operators=[
                CatalogOperator(name="ts_rank", min_args=2, max_args=2),
                CatalogOperator(name="rank", min_args=1, max_args=1),
            ],
        )

        agent_rand = RandomSearchAgent(catalog=custom_catalog)
        scen = DynamicRandomizedScenario(catalog=custom_catalog, seed=555)
        landscape = SyntheticAlphaLandscape(seed=555, scenario=scen)

        res_rand = agent_rand.run(landscape, budget=5)
        assert res_rand.simulations_conducted <= 5
        assert len(res_rand.simulated_candidates) > 0

    def test_autonomous_agent_no_hardcoded_reversal_fallback_bias(self) -> None:
        """Verify AutonomousResearchAgent fallback hypothesis uses generic dynamic statement."""
        custom_catalog = BrainCatalog(
            catalog_version="v1-custom",
            fields=[CatalogField(name="custom_val", category="price")],
            operators=[CatalogOperator(name="rank", min_args=1, max_args=1)],
        )
        agent_auto = AutonomousResearchAgent(catalog=custom_catalog)
        scen = DynamicRandomizedScenario(catalog=custom_catalog, seed=100)
        landscape = SyntheticAlphaLandscape(seed=100, scenario=scen)

        res_auto = agent_auto.run(landscape, budget=5)
        assert res_auto.simulations_conducted <= 5
        for trace in res_auto.extra_metrics.get("decision_traces", []):
            assert (
                "reversal with decay smoothing" not in trace.decision_rationale.lower()
            )
