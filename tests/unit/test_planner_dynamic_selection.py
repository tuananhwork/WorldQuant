"""Unit tests for Dynamic Target Region & Universe Selection in Planner Agent."""

from __future__ import annotations

from brain_research.application.planner import (
    ExperimentPlanner,
    PlannerAgent,
    PlannerConfig,
    create_candidate_generation_request,
    create_research_plan,
    select_optimal_universe,
)
from brain_research.domain.alpha import default_catalog
from brain_research.domain.models import (
    CandidateGenerationRequest,
    ResearchHypothesis,
)


class TestPlannerDynamicRegionUniverseSelection:
    """Test suite verifying dynamic target region & universe selection in Planner Agent."""

    def test_planner_config_matrix_profile_selection(self) -> None:
        """1. PlannerConfig selects region and universe from matrix profile."""
        config = PlannerConfig()
        matrix_profile = {"region": "EUR", "universe": "TOP1200"}

        region, universe = config.select_region_universe(matrix_profile=matrix_profile)
        assert region == "EUR"
        assert universe == "TOP1200"

    def test_planner_config_matrix_profiles_cycling(self) -> None:
        """2. PlannerConfig cycles through matrix_profiles list using step_index."""
        matrix_profiles = [
            {"region": "EUR", "universe": "TOP1200"},
            {"region": "ASI", "universe": "TOP500"},
            {"region": "USA", "universe": "TOP3000"},
        ]
        config = PlannerConfig(matrix_profiles=matrix_profiles)

        r0, u0 = config.select_region_universe(step_index=0)
        assert r0 == "EUR"
        assert u0 == "TOP1200"

        r1, u1 = config.select_region_universe(step_index=1)
        assert r1 == "ASI"
        assert u1 == "TOP500"

        r2, u2 = config.select_region_universe(step_index=2)
        assert r2 == "USA"
        assert u2 == "TOP3000"

        r3, u3 = config.select_region_universe(step_index=3)
        assert r3 == "EUR"
        assert u3 == "TOP1200"

    def test_planner_config_hypothesis_keyword_detection(self) -> None:
        """3. PlannerConfig extracts region and universe from hypothesis text."""
        config = PlannerConfig()
        hyp_eur = ResearchHypothesis(
            hypothesis_id="h1",
            statement="European market momentum signal in EUR TOP1200 equities",
        )
        r_eur, u_eur = config.select_region_universe(hypothesis=hyp_eur)
        assert r_eur == "EUR"
        assert u_eur == "TOP1200"

        hyp_asi = ResearchHypothesis(
            hypothesis_id="h2",
            statement="Asia Pacific reversal alpha using ASI TOP500 universe",
        )
        r_asi, u_asi = config.select_region_universe(hypothesis=hyp_asi)
        assert r_asi == "ASI"
        assert u_asi == "TOP500"

    def test_planner_config_region_universe_cycling(self) -> None:
        """4. PlannerConfig cycles through target_regions and target_universes when no matrix profile is set."""
        config = PlannerConfig(
            target_regions=["USA", "EUR", "ASI"],
            target_universes=["TOP3000", "TOP500", "TOP1200", "TOP1000"],
        )

        r0, u0 = config.select_region_universe(step_index=0)
        assert r0 == "USA"
        assert u0 == "TOP3000"

        r1, u1 = config.select_region_universe(step_index=1)
        assert r1 == "EUR"
        assert u1 == "TOP500"

        r2, u2 = config.select_region_universe(step_index=2)
        assert r2 == "ASI"
        assert u2 == "TOP1200"

        r3, u3 = config.select_region_universe(step_index=3)
        assert r3 == "USA"
        assert u3 == "TOP1000"

    def test_planner_config_default_fallback(self) -> None:
        """5. PlannerConfig falls back to default_region and default_universe."""
        config = PlannerConfig()
        hyp = ResearchHypothesis(hypothesis_id="h0", statement="Generic price signal")
        region, universe = config.select_region_universe(hypothesis=hyp)
        assert region == "USA"
        assert universe == "TOP3000"

    def test_create_research_plan_injects_dynamic_settings(self) -> None:
        """6. create_research_plan sets target_region, target_universe, and candidate settings."""
        hyp = ResearchHypothesis(
            hypothesis_id="h_eur", statement="Asian equities reversion"
        )
        matrix_profile = {"region": "ASI", "universe": "TOP500"}

        plan = create_research_plan(
            hypothesis=hyp,
            matrix_profile=matrix_profile,
        )

        assert plan.target_region == "ASI"
        assert plan.target_universe == "TOP500"
        assert plan.settings["region"] == "ASI"
        assert plan.settings["universe"] == "TOP500"
        assert plan.parameters["target_region"] == "ASI"
        assert plan.parameters["target_universe"] == "TOP500"

    def test_create_candidate_generation_request_passes_settings(self) -> None:
        """7. create_candidate_generation_request includes target region/universe in settings."""
        hyp = ResearchHypothesis(
            hypothesis_id="h_asi", statement="Signal for ASI TOP1000"
        )
        plan = create_research_plan(hypothesis=hyp)

        req = create_candidate_generation_request(plan, hypothesis=hyp)

        assert isinstance(req, CandidateGenerationRequest)
        assert req.target_region == "ASI"
        assert req.target_universe == "TOP1000"
        assert req.settings["region"] == "ASI"
        assert req.settings["universe"] == "TOP1000"

    def test_planner_agent_end_to_end(self) -> None:
        """8. PlannerAgent delegates dynamic plan creation and candidate request generation."""
        config = PlannerConfig(
            target_regions=["EUR", "ASI"],
            target_universes=["TOP1200", "TOP500"],
        )
        catalog = default_catalog()
        agent = PlannerAgent(config=config, catalog=catalog)

        hyp = ResearchHypothesis(
            hypothesis_id="h_test", statement="Generic multi-region alpha"
        )

        # Step 0 -> EUR TOP1200
        plan0 = agent.create_research_plan(hypothesis=hyp, step_index=0)
        assert plan0.target_region == "EUR"
        assert plan0.target_universe == "TOP1200"
        assert plan0.settings["region"] == "EUR"
        assert plan0.settings["universe"] == "TOP1200"

        req0 = agent.create_candidate_generation_request(plan0)
        assert req0.target_region == "EUR"
        assert req0.target_universe == "TOP1200"
        assert req0.settings["region"] == "EUR"
        assert req0.settings["universe"] == "TOP1200"

        # Step 1 -> ASI TOP500
        plan1 = agent.create_research_plan(hypothesis=hyp, step_index=1)
        assert plan1.target_region == "ASI"
        assert plan1.target_universe == "TOP500"
        assert plan1.settings["region"] == "ASI"
        assert plan1.settings["universe"] == "TOP500"

    def test_experiment_planner_dynamic_selection(self) -> None:
        """9. ExperimentPlanner.plan_next_experiment sets dynamic region and universe."""
        catalog = default_catalog()
        config = PlannerConfig(default_region="EUR", default_universe="TOP1200")
        planner = ExperimentPlanner(catalog=catalog, config=config)

        hyp = ResearchHypothesis(
            hypothesis_id="h_exp", statement="Volume weighting alpha"
        )
        plan = planner.plan_next_experiment(
            hypothesis=hyp,
            prior_experiments=[],
        )

        assert plan.target_region == "EUR"
        assert plan.target_universe == "TOP1200"
        assert plan.settings["region"] == "EUR"
        assert plan.settings["universe"] == "TOP1200"

    def test_select_optimal_universe_least_crowded_prioritizes_fewer_submissions(
        self,
    ) -> None:
        """10. select_optimal_universe picks universe with fewer submitted alphas."""
        matrix_profiles = [
            {"region": "USA", "universe": "TOP3000"},
            {"region": "USA", "universe": "TOP500"},
            {"region": "USA", "universe": "TOP1000"},
        ]
        submitted_records = [
            {"settings": {"universe": "TOP3000"}},
            {"settings": {"universe": "TOP3000"}},
            {"settings": {"universe": "TOP3000"}},
            {"settings": {"universe": "TOP1000"}},
        ]
        # TOP3000 has 3, TOP1000 has 1, TOP500 has 0
        chosen = select_optimal_universe(
            matrix_profiles=matrix_profiles,
            submitted_records=submitted_records,
            mode="least_crowded",
            step_index=0,
        )
        assert chosen["universe"] == "TOP500"

    def test_select_optimal_universe_least_crowded_tie_break(self) -> None:
        """11. select_optimal_universe tie-breaks with step_index across equal-count universes."""
        matrix_profiles = [
            {"region": "USA", "universe": "TOP3000"},
            {"region": "USA", "universe": "TOP500"},
            {"region": "USA", "universe": "TOP1000"},
        ]
        submitted_records = [
            {"settings": {"universe": "TOP3000"}},
        ]
        # TOP500 and TOP1000 both have 0 count
        pick0 = select_optimal_universe(
            matrix_profiles=matrix_profiles,
            submitted_records=submitted_records,
            mode="least_crowded",
            step_index=0,
        )
        assert pick0["universe"] == "TOP500"

        pick1 = select_optimal_universe(
            matrix_profiles=matrix_profiles,
            submitted_records=submitted_records,
            mode="least_crowded",
            step_index=1,
        )
        assert pick1["universe"] == "TOP1000"

    def test_select_optimal_universe_round_robin_and_fixed(self) -> None:
        """12. select_optimal_universe handles round_robin and fixed modes."""
        matrix_profiles = [
            {"region": "USA", "universe": "TOP3000"},
            {"region": "USA", "universe": "TOP500"},
        ]
        # Fixed
        fixed = select_optimal_universe(matrix_profiles, mode="fixed")
        assert fixed["universe"] == "TOP3000"

        # Round Robin
        rr0 = select_optimal_universe(matrix_profiles, mode="round_robin", step_index=0)
        assert rr0["universe"] == "TOP3000"
        rr1 = select_optimal_universe(matrix_profiles, mode="round_robin", step_index=1)
        assert rr1["universe"] == "TOP500"
        rr2 = select_optimal_universe(matrix_profiles, mode="round_robin", step_index=2)
        assert rr2["universe"] == "TOP3000"
