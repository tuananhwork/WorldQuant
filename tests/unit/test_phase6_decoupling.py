"""Unit tests for Phase 6 Semantic & Pipeline Decoupling.

Verifies state semantics (GENERATED -> VALIDATED -> SIMULATED -> ROBUST -> DISCOVERED -> PORTFOLIO_ANALYZED -> PORTFOLIO_SELECTED),
the strict decoupling of Single Alpha Discovery Mode from Portfolio Integration Mode,
and that non-selected discovered alphas are never retroactively demoted to REJECTED.
"""

from __future__ import annotations

from brain_research.application.portfolio import PortfolioIntelligence
from brain_research.benchmark.agents import (
    AutonomousResearchAgent,
    SimpleHeuristicAgent,
)
from brain_research.benchmark.landscape import SyntheticAlphaLandscape
from brain_research.benchmark.metrics import BenchmarkMetricsCalculator
from brain_research.benchmark.scenarios import get_scenario
from brain_research.domain.models import AlphaCandidate, CandidateStatus


class TestPhase6Decoupling:
    """Test suite for Phase 6 pipeline & state semantics decoupling."""

    def test_candidate_status_enum_completeness(self) -> None:
        """1. Verify CandidateStatus enum includes all Phase 6 lifecycle states."""
        assert CandidateStatus.GENERATED == "GENERATED"
        assert CandidateStatus.VALIDATED == "VALIDATED"
        assert CandidateStatus.SIMULATED == "SIMULATED"
        assert CandidateStatus.ROBUST == "ROBUST"
        assert CandidateStatus.DISCOVERED == "DISCOVERED"
        assert CandidateStatus.PORTFOLIO_ANALYZED == "PORTFOLIO_ANALYZED"
        assert CandidateStatus.PORTFOLIO_SELECTED == "PORTFOLIO_SELECTED"

    def test_discovery_mode_preserves_discovered_candidates(self) -> None:
        """2. Verify Single Alpha Discovery Mode populates DISCOVERED alphas without portfolio rejection."""
        scen_obj = get_scenario("MOMENTUM_FRIENDLY", seed=42)
        ls = SyntheticAlphaLandscape(scenario=scen_obj, seed=42)

        agent = AutonomousResearchAgent(
            enable_portfolio_awareness=True,
            enable_robustness=True,
            enable_memory=True,
            enable_adaptive_exploration=False,  # deterministic template sampling
        )
        res = agent.run(ls, budget=10)

        # Verify discovery pool contains accepted discoveries
        assert res.accepted_discoveries is not None
        assert len(res.accepted_discoveries) > 0

        # Calculate metrics
        calc = BenchmarkMetricsCalculator(ls)
        report = calc.calculate_metrics(res, seed=42)
        assert report.viable_alpha_discovery_rate is not None
        assert report.viable_alpha_discovery_rate.viable_count > 0
        assert report.viable_alpha_discovery_rate.rate > 0.0

    def test_portfolio_integration_decoupled_selection(self) -> None:
        """3. Verify Portfolio Integration Mode selects subset without demoting DISCOVERED alphas."""
        portfolio_svc = PortfolioIntelligence()

        cand1 = AlphaCandidate(
            candidate_id="cand-1",
            hypothesis_id="hyp-1",
            expression="ts_rank(close, 10)",
            fingerprint="fp-1",
            status=CandidateStatus.DISCOVERED,
        )
        cand2 = AlphaCandidate(
            candidate_id="cand-2",
            hypothesis_id="hyp-1",
            expression="ts_rank(close, 10)",  # Identical expression -> Correlated/Duplicate
            fingerprint="fp-2",
            status=CandidateStatus.DISCOVERED,
        )

        discovered_pool = [
            {
                "cand": cand1,
                "expression": cand1.expression,
                "sharpe": 1.50,
                "status": CandidateStatus.DISCOVERED,
            },
            {
                "cand": cand2,
                "expression": cand2.expression,
                "sharpe": 1.45,
                "status": CandidateStatus.DISCOVERED,
            },
        ]

        selected = portfolio_svc.select_portfolio_subset(
            discovered_pool=discovered_pool
        )

        # cand1 should be selected, cand2 analyzed but not selected for portfolio
        assert len(selected) >= 1
        assert cand1.status == CandidateStatus.PORTFOLIO_SELECTED

        # Non-selected candidate cand2 must NOT be REJECTED; status becomes PORTFOLIO_ANALYZED
        assert cand2.status == CandidateStatus.PORTFOLIO_ANALYZED
        assert discovered_pool[1]["status"] == CandidateStatus.PORTFOLIO_ANALYZED
