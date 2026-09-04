"""Unit tests for Portfolio-Level Alpha Discovery capability.

Verifies mathematical validity, correlation stability, negative-correlation handling,
factor saturation detection, promotion safety gates, and capability boundary honesty.
"""

from __future__ import annotations

from brain_research.application.planner import ExperimentPlanner
from brain_research.application.promotion import PromotionService
from brain_research.domain.alpha import default_catalog
from brain_research.domain.cartography import FactorCartography, FactorTheme
from brain_research.domain.models import (
    AlphaCandidate,
    EvaluationDecision,
    Experiment,
    ResearchHypothesis,
)
from brain_research.domain.portfolio import (
    AlphaReturnSeries,
    CapabilityStatus,
    CorrelationEngine,
    LocalCorrelationEngine,
    LocalPortfolioNoveltyHook,
    PortfolioAssessment,
    PortfolioPolicyOutcome,
    RemoteCorrelationEngineAdapter,
)
from brain_research.domain.promotion import (
    AlphaPromotionPolicy,
    PromotionStage,
)
from brain_research.domain.robustness import (
    RobustnessReport,
    RobustnessStatus,
    RobustnessTestType,
)


def _make_candidate(expr: str, cid: str = "cand1") -> AlphaCandidate:
    return AlphaCandidate(candidate_id=cid, expression=expr, fingerprint=f"fp_{cid}")


def test_pairwise_correlation_highly_correlated() -> None:
    """Numerical correlation analyzer correctly detects highly correlated signals (r > 0.95)."""
    returns_a = [0.01 * (i % 7 - 3) for i in range(100)]
    returns_b = [0.01 * (i % 7 - 3) + 0.0001 * (i % 2) for i in range(100)]

    r_pearson, n_p, reason_p = CorrelationEngine.pearson(returns_a, returns_b)
    r_spearman, n_s, reason_s = CorrelationEngine.spearman(returns_a, returns_b)

    assert r_pearson is not None and r_pearson > 0.95
    assert r_spearman is not None and r_spearman > 0.95
    assert n_p == 100
    assert reason_p == "OK"


def test_pairwise_correlation_negatively_correlated() -> None:
    """Numerical correlation analyzer detects negatively correlated signals (r = -1.0)."""
    returns_a = [0.01 * (i % 7 - 3) for i in range(100)]
    returns_b = [-0.01 * (i % 7 - 3) for i in range(100)]

    r_pearson, n, reason = CorrelationEngine.pearson(returns_a, returns_b)
    assert r_pearson == -1.0
    assert reason == "OK"


def test_pairwise_correlation_uncorrelated() -> None:
    """Numerical correlation analyzer detects orthogonal/uncorrelated signals (r ~ 0.0)."""
    returns_a = [1.0, 0.0, -1.0, 0.0] * 25
    returns_b = [0.0, 1.0, 0.0, -1.0] * 25

    r_pearson, n, reason = CorrelationEngine.pearson(returns_a, returns_b)
    assert r_pearson is not None and abs(r_pearson) < 0.10


def test_inverse_alpha_correlation_is_flagged_as_redundant() -> None:
    """Adversarial check: Inverse alpha signal (r = -1.0) is treated as statistically redundant (|r| = 1.0)."""
    hook = LocalPortfolioNoveltyHook()
    cand = _make_candidate("-1 * rank(close - open)")
    existing_expr = "rank(close - open)"

    returns_existing = [0.002 * (i % 5 - 2) for i in range(100)]
    returns_inverse = [-1.0 * r for r in returns_existing]

    assessment = hook.assess_portfolio_fit(
        candidate=cand,
        existing_expressions=[existing_expr],
        candidate_sharpe=1.5,
        candidate_returns=returns_inverse,
        existing_returns_map={existing_expr: returns_existing},
    )

    assert assessment.max_absolute_correlation == 1.0
    assert assessment.diversification_ratio == 0.0  # Orthogonality = 1.0 - |r| = 0.0
    assert (
        assessment.policy_outcome
        == PortfolioPolicyOutcome.INDIVIDUALLY_STRONG_BUT_REDUNDANT
    )
    assert assessment.is_portfolio_ready is False
    assert any(
        "PORTFOLIO_CORRELATION_TOO_HIGH" in r for r in assessment.rejection_reasons
    )


def test_unstable_rolling_correlation_detected() -> None:
    """Correlation stability analyzer detects regime-sensitive rolling correlations."""
    # Alternates between strongly positive and strongly negative correlation
    returns_a = [0.01 * (i % 5 - 2) for i in range(100)]
    returns_b = [
        0.01 * (i % 5 - 2) if i < 50 else -0.01 * (i % 5 - 2) for i in range(100)
    ]

    mean_rc, std_rc, is_sensitive = CorrelationEngine.compute_stability(
        returns_a, returns_b, window=25
    )

    assert is_sensitive is True
    assert std_rc is not None and std_rc > 0.30

    hook = LocalPortfolioNoveltyHook()
    cand = _make_candidate("ts_rank(close, 10)")
    assessment = hook.assess_portfolio_fit(
        candidate=cand,
        existing_expressions=["rank(open)"],
        candidate_sharpe=1.40,
        candidate_returns=returns_b,
        existing_returns_map={"rank(open)": returns_a},
    )

    assert any("UNSTABLE_REGIME_SENSITIVE" in r for r in assessment.rejection_reasons)
    assert assessment.is_portfolio_ready is False


def test_insufficient_time_series_data() -> None:
    """Insufficient time-series observations (< 10) return INSUFFICIENT_DATA status."""
    hook = LocalPortfolioNoveltyHook()
    cand = _make_candidate("rank(close)")
    short_returns = [0.01, 0.02, -0.01]

    assessment = hook.assess_portfolio_fit(
        candidate=cand,
        existing_expressions=["rank(open)"],
        candidate_sharpe=1.50,
        candidate_returns=short_returns,
        existing_returns_map={"rank(open)": [0.01, 0.01, 0.01]},
    )

    assert assessment.policy_outcome == PortfolioPolicyOutcome.INSUFFICIENT_DATA
    assert assessment.is_portfolio_ready is False
    assert "INSUFFICIENT_TIME_SERIES_OBSERVATIONS" in assessment.rejection_reasons


def test_degenerate_constant_return_series() -> None:
    """Constant return series with zero variance returns r=0.0 and DEGENERATE_CONSTANT_SERIES reason."""
    returns_const = [0.01] * 50
    returns_var = [0.01 * (i % 5) for i in range(50)]

    r, n, reason = CorrelationEngine.pearson(returns_const, returns_var)
    assert r == 0.0
    assert reason == "DEGENERATE_CONSTANT_SERIES"


def test_portfolio_saturation_detection() -> None:
    """FactorCartography detects crowded themes and reflects saturation in PortfolioAssessment."""
    cartography = FactorCartography()
    theme = FactorTheme.PRICE_MOMENTUM_REVERSAL

    cartography.record_promoted_alpha(theme, "ts_decay_linear(rank(close), 5)")
    cartography.record_promoted_alpha(theme, "ts_decay_linear(rank(close), 10)")
    cartography.record_promoted_alpha(theme, "ts_rank(close, 20)")

    assert cartography.is_theme_saturated(theme) is True
    assert cartography.get_theme_saturation_score(theme) >= 0.60

    hook = LocalPortfolioNoveltyHook()
    cand = _make_candidate("rank(close - open)")
    assessment = hook.assess_portfolio_fit(
        candidate=cand,
        existing_expressions=["ts_decay_linear(rank(close), 5)"],
        candidate_sharpe=1.20,
        cartography=cartography,
    )

    assert assessment.diversification_assessment is not None
    assert assessment.diversification_assessment.is_theme_saturated is True
    assert (
        assessment.policy_outcome
        == PortfolioPolicyOutcome.INDIVIDUALLY_STRONG_BUT_REDUNDANT
    )
    assert any("FACTOR_THEME_SATURATED" in r for r in assessment.rejection_reasons)


def test_diversification_scoring_uncorrelated_candidate() -> None:
    """Uncorrelated candidate in underexplored theme achieves high diversification ratio and positive marginal score."""
    hook = LocalPortfolioNoveltyHook()
    cand = _make_candidate("group_rank(pe, subindustry)")
    existing_expr = "ts_decay_linear(rank(close), 5)"

    returns_cand = [0.001 * (i % 11 + 1) for i in range(120)]
    returns_existing = [0.001 * ((i * 3) % 7 + 1) for i in range(120)]

    assessment = hook.assess_portfolio_fit(
        candidate=cand,
        existing_expressions=[existing_expr],
        candidate_sharpe=1.65,
        candidate_returns=returns_cand,
        existing_returns_map={existing_expr: returns_existing},
    )

    assert assessment.diversification_ratio > 0.50
    assert (
        assessment.policy_outcome == PortfolioPolicyOutcome.BOTH_STRONG_AND_DIVERSIFYING
    )
    assert assessment.is_portfolio_ready is True
    assert len(assessment.rejection_reasons) == 0


def test_diversification_cannot_bypass_failed_robustness() -> None:
    """Adversarial check: High diversification NEVER bypasses a failed robustness test."""
    policy = AlphaPromotionPolicy(min_sharpe=1.0, allow_diversifying_promotion=True, require_authoritative_holdout=False)
    service = PromotionService(policy)

    cand = _make_candidate("group_rank(roe, subindustry)", cid="c_fragile")
    eval_dec = EvaluationDecision(
        candidate_id="c_fragile",
        policy_version="v1",
        passed=True,
        scorecard={"sharpe": 1.10, "turnover": 0.30, "fitness": 0.85},
    )
    # Robustness failed!
    rob_rep = RobustnessReport(
        candidate_id="c_fragile",
        test_type=RobustnessTestType.DECAY,
        base_expression="group_rank(roe, subindustry)",
        passed=False,
        status=RobustnessStatus.FRAGILE,
        configurations_tested=4,
        passed_count=1,
        failed_count=3,
        pass_rate=0.25,
        deflated_sharpe_ratio=0.40,
        confidence=0.40,
    )
    # Extremely diversifying portfolio assessment
    port_assess = PortfolioAssessment(
        candidate_id="c_fragile",
        expression="group_rank(roe, subindustry)",
        is_structurally_novel=True,
        structural_novelty_score=0.90,
        max_correlation=0.02,
        marginal_sharpe_gain=0.20,
        combined_portfolio_sharpe=1.65,
        diversification_ratio=0.95,
        is_portfolio_ready=True,
        policy_outcome=PortfolioPolicyOutcome.INDIVIDUALLY_MODERATE_BUT_HIGHLY_DIVERSIFYING,
    )

    decision = service.certify_candidate(
        candidate=cand,
        evaluation=eval_dec,
        robustness=rob_rep,
        portfolio=port_assess,
    )

    assert decision.promoted is False
    assert decision.stage != PromotionStage.PROMOTED
    assert any("ROBUSTNESS_FAILED" in r for r in decision.rejection_reasons)


def test_planner_behavior_influenced_by_portfolio_feedback() -> None:
    """ExperimentPlanner proposes diversifying transformations when portfolio feedback indicates theme saturation."""
    catalog = default_catalog()
    planner = ExperimentPlanner(catalog)
    cartography = FactorCartography()

    cartography.record_promoted_alpha(
        FactorTheme.PRICE_MOMENTUM_REVERSAL, "rank(close)"
    )
    cartography.record_promoted_alpha(
        FactorTheme.PRICE_MOMENTUM_REVERSAL, "ts_rank(close, 5)"
    )
    cartography.record_promoted_alpha(
        FactorTheme.PRICE_MOMENTUM_REVERSAL, "ts_decay_linear(rank(close), 5)"
    )

    hyp = ResearchHypothesis(
        hypothesis_id="h1",
        goal_id="g1",
        title="Momentum Hypothesis",
        statement="Short term price momentum predicts future returns",
    )

    cand_exp = _make_candidate("rank(close - open)", cid="exp1_cand")
    prior_exp = Experiment(
        experiment_id="exp1",
        hypothesis_id="h1",
        candidate=cand_exp,
        rejection_reasons=[
            "PORTFOLIO_CORRELATION_TOO_HIGH:0.75>0.50",
            "FACTOR_THEME_SATURATED:PRICE_MOMENTUM_REVERSAL",
        ],
        metrics={"sharpe": 1.20, "turnover": 0.40},
    )

    plan = planner.plan_next_experiment(
        hypothesis=hyp,
        prior_experiments=[prior_exp],
        cartography=cartography,
    )

    assert plan.parameters.get("portfolio_feedback_applied") is True
    assert any(
        op in plan.proposed_expression
        for op in (
            "group_neutralize",
            "group_zscore",
            "group_scale",
            "winsorize",
            "multiply",
        )
    )
    assert (
        "redundancy" in plan.rationale.lower()
        or "diversifying" in plan.objective.lower()
    )


def test_capability_boundary_honesty() -> None:
    """Remote correlation engine adapter honestly reports NOT_AVAILABLE when disconnected."""
    adapter = RemoteCorrelationEngineAdapter(is_connected=False)
    assert adapter.get_capability_status() == CapabilityStatus.NOT_AVAILABLE

    series_a = AlphaReturnSeries(alpha_id="a1", returns=[0.01] * 20)
    series_b = AlphaReturnSeries(alpha_id="b1", returns=[0.02] * 20)

    pw = adapter.compute_pairwise(series_a, series_b)
    assert pw.status == CapabilityStatus.NOT_AVAILABLE
    assert pw.pearson_correlation is None
    assert pw.is_statistically_valid is False
    assert pw.reason == "WORLDQUANT_REMOTE_CORRELATION_API_NOT_CONNECTED"

    local_engine = LocalCorrelationEngine()
    assert local_engine.get_capability_status() == CapabilityStatus.LOCAL_APPROXIMATION
    pw_local = local_engine.compute_pairwise(series_a, series_b)
    assert pw_local.status == CapabilityStatus.LOCAL_APPROXIMATION
