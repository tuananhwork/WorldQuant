"""Unit tests for Portfolio Return Correlation, Marginal Sharpe, and Assessment."""

from __future__ import annotations

from brain_research.domain.models import AlphaCandidate
from brain_research.domain.models_core import EvidenceProvenance, FitnessMode
from brain_research.domain.models_execution import EvaluationDecision
from brain_research.domain.portfolio_correlation import CapabilityStatus
from brain_research.domain.portfolio_fit import (
    LocalPortfolioNoveltyHook,
    PortfolioAssessment,
)
from brain_research.domain.portfolio_vectors import PortfolioMatrixEngine
from brain_research.domain.promotion import (
    AlphaPromotionPolicy,
    PromotionStage,
)
from brain_research.domain.robustness_analysis import (
    RobustnessReport,
    RobustnessStatus,
    RobustnessTestType,
)


def test_portfolio_marginal_sharpe_calculation() -> None:
    """Marginal Sharpe contribution is positive when adding an uncorrelated alpha."""
    existing = ["rank(close - open)"]
    candidate = "group_neutralize(group_rank(pe, subindustry), sector)"

    marginal_s, combined_s, max_corr, div_ratio, status = (
        PortfolioMatrixEngine.calculate_marginal_contribution(
            candidate_expr=candidate,
            candidate_sharpe=1.60,
            existing_expressions=existing,
        )
    )

    assert combined_s > 0.0
    assert max_corr < 0.50
    assert div_ratio > 0.0


def test_portfolio_matrix_engine_ingests_real_simulation_returns() -> None:
    """Real return vectors override AST fallback and report AVAILABLE status."""
    from brain_research.domain.portfolio_correlation import CapabilityStatus

    existing_expr = "rank(close - open)"
    cand_expr = "ts_rank(volume, 10)"

    # Synthetic real PnL vectors (e.g. from WQB simulation response)
    real_cand_returns = [0.001 * (i % 5 - 2) for i in range(252)]
    real_existing_returns = [0.0008 * (-(i % 5 - 2)) for i in range(252)]
    existing_map = {existing_expr: real_existing_returns}

    marginal_s, comb_s, max_c, div_r, status = (
        PortfolioMatrixEngine.calculate_marginal_contribution(
            candidate_expr=cand_expr,
            candidate_sharpe=1.80,
            existing_expressions=[existing_expr],
            candidate_returns=real_cand_returns,
            existing_returns_map=existing_map,
        )
    )

    assert status == CapabilityStatus.AVAILABLE
    assert max_c == 1.0  # Perfect inverse correlation in synthetic test vectors


def test_portfolio_assessment_detects_high_correlation() -> None:
    """PortfolioAssessment flags high correlation when candidate is closely related."""
    hook = LocalPortfolioNoveltyHook()
    existing = ["rank(close - open)"]
    cand = AlphaCandidate(
        candidate_id="c1",
        expression="rank(close - open)",
        fingerprint="fp1",
    )

    assessment = hook.assess_portfolio_fit(cand, existing, candidate_sharpe=1.5)
    assert assessment.is_structurally_novel is False
    assert assessment.is_portfolio_ready is False
    assert any("STRUCTURAL_SIMILARITY" in r for r in assessment.rejection_reasons)


def test_promotion_policy_rejects_on_portfolio_correlation() -> None:
    """Promotion policy rejects candidate if portfolio correlation exceeds max limit."""
    policy = AlphaPromotionPolicy(
        max_portfolio_correlation=0.50,
        min_marginal_sharpe_gain=0.0,
    )
    cand = AlphaCandidate(
        candidate_id="c1",
        expression="rank(close)",
        fingerprint="fp1",
    )
    eval_dec = EvaluationDecision(
        candidate_id="c1",
        policy_version="v1",
        passed=True,
        scorecard={"sharpe": 1.5, "turnover": 0.3, "fitness": 1.2},
        provenance=EvidenceProvenance.AUTHORITATIVE,
        metrics_source="worldquant_api",
        fitness_mode=FitnessMode.EMPIRICAL,
        metric_sets={"train": {"sharpe": 1.5}, "test": {"sharpe": 1.2}},
        train_dataset_id="train-c1",
        test_dataset_id="test-c1",
    )
    rob_rep = RobustnessReport(
        candidate_id="c1",
        test_type=RobustnessTestType.DECAY,
        base_expression="rank(close)",
        passed=True,
        status=RobustnessStatus.ROBUST,
        configurations_tested=4,
        passed_count=4,
        failed_count=0,
        pass_rate=1.0,
        deflated_sharpe_ratio=0.95,
        confidence=0.90,
    )
    port_fail = PortfolioAssessment(
        candidate_id="c1",
        expression="rank(close)",
        is_structurally_novel=True,
        structural_novelty_score=0.80,
        max_correlation=0.75,
        marginal_sharpe_gain=0.02,
    )

    decision = policy.evaluate_promotion(
        candidate=cand,
        evaluation=eval_dec,
        robustness=rob_rep,
        portfolio=port_fail,
    )

    assert decision.promoted is False
    assert decision.stage == PromotionStage.ROBUST
    assert any("PORTFOLIO_CORRELATION" in r for r in decision.rejection_reasons)


def test_promotion_policy_accepts_novel_uncorrelated_candidate() -> None:
    """Promotes candidate when quality, robustness, and portfolio gates pass."""
    policy = AlphaPromotionPolicy(
        max_portfolio_correlation=0.50,
        min_marginal_sharpe_gain=0.0,
    )
    cand = AlphaCandidate(
        candidate_id="c2",
        expression="group_rank(pe, subindustry)",
        fingerprint="fp2",
    )
    eval_dec = EvaluationDecision(
        candidate_id="c2",
        policy_version="v1",
        passed=True,
        scorecard={"sharpe": 1.6, "turnover": 0.25, "fitness": 1.4},
        provenance=EvidenceProvenance.AUTHORITATIVE,
        metrics_source="worldquant_api",
        fitness_mode=FitnessMode.EMPIRICAL,
        metric_sets={"train": {"sharpe": 1.6}, "test": {"sharpe": 1.4}},
        train_dataset_id="train-c2",
        test_dataset_id="test-c2",
    )
    rob_rep = RobustnessReport(
        candidate_id="c2",
        test_type=RobustnessTestType.DECAY,
        base_expression="group_rank(pe, subindustry)",
        passed=True,
        status=RobustnessStatus.ROBUST,
        configurations_tested=4,
        passed_count=4,
        failed_count=0,
        pass_rate=1.0,
        deflated_sharpe_ratio=0.95,
        confidence=0.90,
    )
    port_pass = PortfolioAssessment(
        candidate_id="c2",
        expression="group_rank(pe, subindustry)",
        is_structurally_novel=True,
        structural_novelty_score=0.90,
        max_correlation=0.12,
        marginal_sharpe_gain=0.15,
        combined_portfolio_sharpe=1.75,
        diversification_ratio=0.35,
        is_portfolio_ready=True,
    )

    decision = policy.evaluate_promotion(
        candidate=cand,
        evaluation=eval_dec,
        robustness=rob_rep,
        portfolio=port_pass,
    )

    assert decision.promoted is True
    assert decision.stage == PromotionStage.PROMOTED
    assert "PORTFOLIO_NOVELTY_PASSED" in decision.passed_gates


def test_calculate_marginal_contribution_mismatched_return_lengths() -> None:
    """Handles returns arrays of differing lengths without raising IndexError."""
    existing_expr = "rank(close - open)"
    cand_expr = "ts_rank(volume, 10)"

    cand_returns = [0.01 * (i % 3 - 1) for i in range(250)]
    existing_returns = [0.02 * (i % 4 - 2) for i in range(200)]  # shorter array
    existing_map = {existing_expr: existing_returns}

    marginal_s, comb_s, max_c, div_r, status = (
        PortfolioMatrixEngine.calculate_marginal_contribution(
            candidate_expr=cand_expr,
            candidate_sharpe=1.5,
            existing_expressions=[existing_expr],
            candidate_returns=cand_returns,
            existing_returns_map=existing_map,
        )
    )

    assert status == CapabilityStatus.AVAILABLE
    assert isinstance(marginal_s, float)
    assert isinstance(comb_s, float)
