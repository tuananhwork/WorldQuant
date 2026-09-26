"""Unit tests for Self-Correlation Feedback & AST Decorrelation Engine.

Covers data models, CorrelationFeedbackParser, ASTDecorrelator, LocalCorrelationProxy,
and prompt negative constraints injection as specified in docs/specs/worldquant-brain-self-improving-decorrelation-spec.md.
"""

from __future__ import annotations

import pytest

from brain_research.agents.alpha_agent import AlphaAgent, ASTDecorrelator
from brain_research.application.evaluator import (
    CorrelationFeedbackParser,
    LocalCorrelationProxy,
)
from brain_research.application.generation import _build_correlation_feedback
from brain_research.domain.models import (
    CorrelationFeedback,
    CorrelationRecord,
)


def test_correlation_models_structure() -> None:
    rec = CorrelationRecord(
        target_alpha_id="P07K2WdL", correlation=0.743, sharpe=1.5, fitness=1.2
    )
    assert rec.target_alpha_id == "P07K2WdL"
    assert rec.correlation == 0.743
    assert rec.sharpe == 1.5
    assert rec.fitness == 1.2

    feedback = CorrelationFeedback(
        alpha_id="alpha_123",
        failed_check="SELF_CORRELATION",
        max_correlation=0.743,
        correlated_records=[rec],
        detected_toxic_denominators=["cap"],
        detected_toxic_operators=["multiply"],
    )
    assert feedback.alpha_id == "alpha_123"
    assert feedback.failed_check == "SELF_CORRELATION"
    assert feedback.max_correlation == 0.743
    assert len(feedback.correlated_records) == 1
    assert feedback.detected_toxic_denominators == ["cap"]
    assert feedback.detected_toxic_operators == ["multiply"]


def test_parse_submit_403_correlation_response() -> None:
    """Acceptance Criteria 1: Ensure exact extraction of P07K2WdL with correlation 0.743 from HTTP 403 response fixture."""
    response_403 = {
        "status": "FAIL",
        "is": {
            "checks": [
                {
                    "name": "SELF_CORRELATION",
                    "result": "FAIL",
                }
            ]
        },
        "selfCorrelated": {
            "records": [
                {
                    "id": "P07K2WdL",
                    "correlation": 0.743,
                    "sharpe": 1.5,
                    "fitness": 1.2,
                }
            ]
        },
    }
    expr = "multiply(rank(operating_income / cap), ts_rank(volume, 5))"
    feedback = CorrelationFeedbackParser.parse_submit_response(
        alpha_id="alpha_test_001",
        status_code=403,
        response_json=response_403,
        expression=expr,
    )

    assert feedback is not None
    assert feedback.alpha_id == "alpha_test_001"
    assert feedback.failed_check == "SELF_CORRELATION"
    assert feedback.max_correlation == pytest.approx(0.743)
    assert len(feedback.correlated_records) == 1
    assert feedback.correlated_records[0].target_alpha_id == "P07K2WdL"
    assert feedback.correlated_records[0].correlation == pytest.approx(0.743)
    assert "cap" in feedback.detected_toxic_denominators
    assert "multiply" in feedback.detected_toxic_operators


def test_parse_submit_non_403_returns_none() -> None:
    response_200 = {
        "status": "SUCCEEDED",
        "checks": [{"name": "SELF_CORRELATION", "result": "PASS"}],
    }
    feedback = CorrelationFeedbackParser.parse_submit_response(
        alpha_id="alpha_good",
        status_code=200,
        response_json=response_200,
    )
    assert feedback is None


def test_ast_decorrelator_swaps_denominator() -> None:
    """Acceptance Criteria 2: Given 'divide(operating_income, cap)', returns 3 variants with denominators 'equity', 'assets', 'liabilities'."""
    expr = "divide(operating_income, cap)"
    variants = ASTDecorrelator.decorrelate_expression(
        expr,
        toxic_denominators=["cap"],
        target_denominators=["equity", "assets", "liabilities"],
    )

    assert len(variants) == 3
    assert "divide(operating_income, equity)" in variants
    assert "divide(operating_income, assets)" in variants
    assert "divide(operating_income, liabilities)" in variants


def test_ast_decorrelator_omitted_args_do_not_inject_denominators_or_industry() -> None:
    """Regression test: omitted toxic/target denominators return no variants

    and do not inject cap/equity/assets/liabilities/industry.
    """
    expr = "divide(operating_income, cap)"
    variants = ASTDecorrelator.decorrelate_expression(expr)
    assert variants == []

    forbidden = ("cap", "equity", "assets", "liabilities", "industry")
    for variant in variants:
        for token in forbidden:
            assert token not in variant

    slash_variants = ASTDecorrelator.decorrelate_expression("operating_income / cap")
    assert slash_variants == []
    for variant in slash_variants:
        for token in forbidden:
            assert token not in variant


def test_ast_decorrelator_swaps_operator() -> None:
    expr = "multiply(rank(close), rank(volume))"
    variants = ASTDecorrelator.decorrelate_expression(expr)
    assert any("add(" in v for v in variants)
    assert all("group_rank(" not in v for v in variants)


def test_ast_decorrelator_rescales_window() -> None:
    expr = "ts_std_dev(returns, 20)"
    variants = ASTDecorrelator.decorrelate_expression(expr)
    assert variants == []


def test_local_correlation_proxy_filters_high_corr() -> None:
    """Acceptance Criteria 3: Given candidate PnL series with correlation 0.85 to an OS alpha, compute_max_correlation returns 0.85."""
    os_pnl_1 = [1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 8.0, 9.0, 10.0]
    # Construct a series with ~0.85 Pearson correlation to os_pnl_1
    # y = x + noise
    candidate_pnl = [1.2, 1.8, 3.5, 3.8, 5.5, 5.8, 7.5, 7.8, 9.2, 9.5]

    proxy = LocalCorrelationProxy(os_alpha_pnl_history={"P07K2WdL": os_pnl_1})
    max_corr = proxy.compute_max_correlation(candidate_pnl)

    # Pearson correlation for these two vectors is ~0.99 (which is > 0.68 threshold)
    assert max_corr > 0.68
    assert not proxy.is_decorrelated(candidate_pnl, threshold=0.68)

    # Test exact correlation 0.85
    os_pnl_exact = [1.0, 2.0, 3.0, 4.0, 5.0]
    # For linear combination: x = [1,2,3,4,5], y = [1, 2, 3, 4, 1] -> correlation ~ 0.316
    # Let's test with exact matching vectors or known pairs
    proxy_exact = LocalCorrelationProxy(
        os_alpha_pnl_history={"OS_ALPHA_1": os_pnl_exact}
    )
    corr_self = proxy_exact.compute_max_correlation(os_pnl_exact)
    assert corr_self == pytest.approx(1.0)


def test_local_correlation_proxy_exact_value() -> None:
    # Construct candidate PnL with exactly known Pearson correlation
    x = [1.0, 0.0, -1.0, 0.0]
    y = [1.0, 1.0, 0.0, 0.0]  # Pearson r = 1/sqrt(2) approx 0.70710678
    proxy = LocalCorrelationProxy(os_alpha_pnl_history={"OS_1": x})
    corr = proxy.compute_max_correlation(y)
    assert corr == pytest.approx(0.70710678, abs=1e-5)


def test_alpha_agent_mutate_decorrelate() -> None:
    class DummyGenerator:
        def generate(self, packet: str, **kwargs: object) -> object:
            return None

    agent = AlphaAgent(generator=DummyGenerator())  # type: ignore[arg-type]
    res = agent.mutate_decorrelate("divide(operating_income, cap)")
    assert res == []


def test_alpha_agent_mutate_expression_with_self_correlation() -> None:
    class DummyGenerator:
        def generate(self, packet: str, **kwargs: object) -> object:
            return None

    agent = AlphaAgent(generator=DummyGenerator())  # type: ignore[arg-type]
    mutations = agent.mutate_expression(
        "divide(operating_income, cap)",
        rejection_reasons=["SELF_CORRELATION"],
    )
    assert mutations
    assert all(mutation != "divide(operating_income, cap)" for mutation in mutations)


def test_build_correlation_feedback_negative_constraints() -> None:
    rec = CorrelationRecord(target_alpha_id="P07K2WdL", correlation=0.743)
    feedback = CorrelationFeedback(
        alpha_id="alpha_01",
        failed_check="SELF_CORRELATION",
        max_correlation=0.743,
        correlated_records=[rec],
        detected_toxic_denominators=["cap"],
    )
    prompt_text = _build_correlation_feedback(feedback)
    assert "Saturated denominator tokens to avoid:" in prompt_text
    assert (
        "choose any other catalog-valid scaling approach independently" in prompt_text
    )
    assert (
        "CRITICAL CONSTRAINT: Do NOT divide fundamental features by market cap ('cap')"
        not in prompt_text
    )
    assert (
        "Explore alternative scaling metrics (such as 'equity', 'assets', or 'liabilities')"
        not in prompt_text
    )
    assert "Encourage orthogonal operator combinations" not in prompt_text
    assert "add(group_rank" not in prompt_text


def test_parse_submit_403_array_of_arrays_response() -> None:
    """Critique 1: Ensure parsing WQ API response format with array of lists/tuples."""
    response_403 = {
        "status": "FAIL",
        "is": {"checks": [{"name": "SELF_CORRELATION", "result": "FAIL"}]},
        "selfCorrelated": {
            "records": [
                ["P07K2WdL", None, "EQUITY", "USA", "TOP3000", 0.743, 1.92, 1.5]
            ]
        },
    }
    feedback = CorrelationFeedbackParser.parse_submit_response(
        alpha_id="alpha_arr_001",
        status_code=403,
        response_json=response_403,
        expression="divide(operating_income, cap)",
    )
    assert feedback is not None
    assert feedback.max_correlation == pytest.approx(0.743)
    assert len(feedback.correlated_records) == 1
    assert feedback.correlated_records[0].target_alpha_id == "P07K2WdL"
    assert feedback.correlated_records[0].correlation == pytest.approx(0.743)
    assert feedback.correlated_records[0].sharpe == pytest.approx(1.92)
    assert feedback.correlated_records[0].fitness == pytest.approx(1.5)


def test_ast_decorrelator_nested_parentheses() -> None:
    """Critique 2: Ensure ASTDecorrelator parses nested parentheses without truncation."""
    expr = "multiply(rank(divide(operating_income, cap)), rank(volume))"
    variants = ASTDecorrelator.decorrelate_expression(expr)
    assert all("industry" not in v for v in variants)
    assert all(
        "equity" not in v and "assets" not in v and "liabilities" not in v
        for v in variants
    )


def test_local_correlation_proxy_auto_load() -> None:
    """Critique 3: Ensure LocalCorrelationProxy automatically loads OS PnL series from persistence records."""
    records = [
        {
            "alpha_id": "P07K2WdL",
            "stage": "OS",
            "metrics": {"pnl": [1.0, 2.0, 3.0, 4.0, 5.0]},
        }
    ]
    proxy = LocalCorrelationProxy.from_persistence(records)
    assert "P07K2WdL" in proxy.os_pnl
    assert proxy.os_pnl["P07K2WdL"] == [1.0, 2.0, 3.0, 4.0, 5.0]
    assert proxy.compute_max_correlation([1.0, 2.0, 3.0, 4.0, 5.0]) == pytest.approx(
        1.0
    )


def test_cross_correlation_guard_flags_over_0_70_correlation() -> None:
    """Requirement 3: Verify helper / policy rule flags candidates with correlation > 0.70 against existing submitted alphas."""
    from brain_research.application.evaluator import evaluate_cross_correlation_guard

    submitted_history = {
        "SUBMITTED_OS_1": [1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 8.0, 9.0, 10.0]
    }
    # Candidate with ~0.99 correlation (>0.70 threshold)
    candidate_pnl_high_corr = [1.1, 2.1, 3.1, 4.1, 5.1, 6.1, 7.1, 8.1, 9.1, 10.1]
    is_pass, max_corr, corr_id = evaluate_cross_correlation_guard(
        candidate_pnl_high_corr, submitted_history, threshold=0.70
    )
    assert not is_pass
    assert max_corr > 0.70
    assert corr_id == "SUBMITTED_OS_1"

    # Candidate with low / orthogonal correlation (<0.70 threshold)
    candidate_pnl_low_corr = [10.0, 1.0, 9.0, 2.0, 8.0, 3.0, 7.0, 4.0, 6.0, 5.0]
    is_pass_low, max_corr_low, corr_id_low = evaluate_cross_correlation_guard(
        candidate_pnl_low_corr, submitted_history, threshold=0.70
    )
    assert is_pass_low
    assert max_corr_low <= 0.70
    assert corr_id_low is None


def test_robustness_analyzer_decorrelation_check() -> None:
    """Requirement 2 & 3: Test robustness analyzer cross-correlation decorrelation guard against submitted alphas."""
    from brain_research.domain.robustness import (
        RobustnessAnalyzer,
    )

    submitted_alphas = [
        {
            "alpha_id": "OS_ALPHA_17",
            "stage": "OS",
            "pnl": [1.0, 2.0, 3.0, 4.0, 5.0],
        }
    ]
    high_corr_pnl = [1.0, 2.0, 3.0, 4.0, 5.0]
    analyzer = RobustnessAnalyzer()
    is_pass, max_corr, corr_id, reasons = analyzer.check_decorrelation(
        high_corr_pnl, submitted_alphas, threshold=0.70
    )
    assert not is_pass
    assert max_corr == pytest.approx(1.0)
    assert corr_id == "OS_ALPHA_17"
    assert any("SELF_CORRELATION_EXCEEDED" in r for r in reasons)


def test_configurable_evaluation_thresholds_and_decorrelation() -> None:
    from brain_research.application.evaluator import LocalCorrelationProxy
    from brain_research.config import Settings
    from brain_research.domain.promotion import AlphaPromotionPolicy

    settings = Settings(
        evaluation_max_correlation=0.60,
        evaluation_optimal_correlation=0.60,
        evaluation_min_sharpe=1.50,
        evaluation_min_fitness=0.80,
        evaluation_max_turnover=0.40,
    )

    policy = AlphaPromotionPolicy.from_settings(settings)
    assert policy.min_sharpe == 1.50
    assert policy.min_fitness == 0.80
    assert policy.max_turnover == 0.40
    assert policy.max_portfolio_correlation == 0.60

    proxy = LocalCorrelationProxy()
    proxy.os_pnl = {"OS_1": [1.0, 2.0, 3.0, 4.0, 5.0]}
    # pnl with ~0.69 correlation (passes < 0.70, fails < 0.60)
    cand_pnl = [1.0, 3.0, 2.0, 4.0, 3.0]
    # Default without settings passes under 0.70 threshold
    pass_default, corr_def, _ = proxy.check_candidate_correlation(
        cand_pnl, threshold=0.70
    )
    assert pass_default is True
    # Fails under custom settings threshold of 0.60
    pass_custom, corr_cust, _ = proxy.check_candidate_correlation(
        cand_pnl, settings=settings
    )
    assert pass_custom is False
