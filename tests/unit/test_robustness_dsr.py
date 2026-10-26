"""Unit tests for Deflated Sharpe Ratio (DSR), AST Parameter Perturbation,
and Multi-evidence Robustness & Promotion gating.
"""

from __future__ import annotations

from brain_research.application.robustness import RobustnessService
from brain_research.domain.alpha import default_catalog
from brain_research.domain.models import AlphaCandidate, CandidateExperiment
from brain_research.domain.models_core import EvidenceProvenance, FitnessMode
from brain_research.domain.models_execution import EvaluationDecision
from brain_research.domain.portfolio_fit import PortfolioAssessment
from brain_research.domain.promotion import (
    AlphaPromotionPolicy,
)
from brain_research.domain.robustness import RobustnessAnalyzer, RobustnessSuite
from brain_research.domain.robustness_analysis import (
    DeflatedSharpeCalculator,
    RobustnessReport,
    RobustnessStatus,
    RobustnessTestType,
)


# ==============================================================================
# 1. Deflated Sharpe Ratio (DSR) Tests
# ==============================================================================
def test_dsr_single_trial_baseline() -> None:
    """A single trial with high Sharpe should have high DSR."""
    calc = DeflatedSharpeCalculator()
    dsr = calc.compute_dsr(
        observed_sharpe=2.0,
        n_trials=1,
        sample_length=252 * 5,
        skewness=0.0,
        kurtosis=3.0,
    )
    assert 0.99 <= dsr <= 1.0


def test_dsr_haircut_on_high_multiple_testing() -> None:
    """As total_trials increases from 1 to 500, DSR should decrease."""
    calc = DeflatedSharpeCalculator()

    # With 10 trials
    dsr_10 = calc.compute_dsr(
        observed_sharpe=1.25,
        n_trials=10,
        all_trial_sharpes=[1.0, 1.25, 0.8, 0.9, 1.4, 0.7, 1.1, 1.3, 0.6, 1.2],
        sample_length=252 * 5,
    )

    # With 500 trials with higher historical variance
    historical_500 = [0.1 * (i % 20) for i in range(500)]
    dsr_500 = calc.compute_dsr(
        observed_sharpe=1.25,
        n_trials=500,
        all_trial_sharpes=historical_500,
        sample_length=252 * 5,
    )

    assert dsr_10 > dsr_500
    # 500 trials with Sharpe 1.25 when variance is high should be penalized
    assert dsr_500 < 0.85


def test_dsr_expected_max_sharpe_properties() -> None:
    """Verify expected maximum Sharpe properties: E[max] increases with N."""
    calc = DeflatedSharpeCalculator()
    emax_1 = calc.expected_max_sharpe(n_trials=1, variance=1.0)
    assert emax_1 == 0.0

    emax_10 = calc.expected_max_sharpe(n_trials=10, variance=1.0)
    emax_100 = calc.expected_max_sharpe(n_trials=100, variance=1.0)
    assert emax_100 > emax_10 > 0.0

    # Higher variance means higher expected max under the null hypothesis
    emax_high_var = calc.expected_max_sharpe(n_trials=50, variance=2.0)
    emax_low_var = calc.expected_max_sharpe(n_trials=50, variance=0.5)
    assert emax_high_var > emax_low_var


def test_dsr_non_normality_adjustment() -> None:
    """Negative skewness and high kurtosis reduce DSR."""
    calc = DeflatedSharpeCalculator()
    all_sharpes = [0.8 + 0.05 * (i % 10) for i in range(25)]
    dsr_normal = calc.compute_dsr(
        observed_sharpe=0.45,
        n_trials=25,
        all_trial_sharpes=all_sharpes,
        sample_length=252 * 2,
        skewness=0.0,
        kurtosis=3.0,
    )
    dsr_fat_tails = calc.compute_dsr(
        observed_sharpe=0.45,
        n_trials=25,
        all_trial_sharpes=all_sharpes,
        sample_length=252 * 2,
        skewness=-1.0,  # strong left tail crash risk
        kurtosis=8.0,  # fat tails
    )
    assert dsr_normal > dsr_fat_tails


# ==============================================================================
# 2. AST Parameter Perturbation Tests
# ==============================================================================
def test_parameter_perturbation_generator_finds_lookbacks() -> None:
    """AST generator should find numeric constants and perturb them."""
    suite = RobustnessSuite(catalog=default_catalog())
    cand = AlphaCandidate(
        candidate_id="cand-ast-test",
        expression="ts_decay_linear(ts_rank(close, 20), 10)",
        fingerprint="fp-ast",
    )
    perturbations = suite.generate_parameter_perturbations(cand)

    assert len(perturbations) >= 2
    expressions = [p.expression for p in perturbations]
    # Check that perturbed windows are present
    assert any(
        "ts_rank(close,16)" in e or "ts_rank(close,24)" in e for e in expressions
    )
    assert any("ts_decay_linear(" in e for e in expressions)


def test_parameter_perturbation_no_crash_on_expressions_without_lookbacks() -> None:
    """Expressions without lookback numbers return an empty list without error."""
    suite = RobustnessSuite(catalog=default_catalog())
    cand = AlphaCandidate(
        candidate_id="cand-no-lookback",
        expression="rank(close - open)",
        fingerprint="fp-no-look",
    )
    perturbations = suite.generate_parameter_perturbations(cand)
    assert len(perturbations) == 0


# ==============================================================================
# 3. Robustness Analyzer & Parameter Cliff Detection
# ==============================================================================
def test_robustness_analyzer_detects_parameter_cliff() -> None:
    """When a parameter perturbation drops Sharpe by >50%, cliff is flagged."""
    analyzer = RobustnessAnalyzer()

    # Base experiment: Sharpe 1.80
    # Variant 1: Sharpe 1.70 (OK)
    # Variant 2: Sharpe 0.50 (Cliff! > 50% drop from 1.80)
    exp1 = CandidateExperiment(
        experiment_id="exp-p1",
        candidate=AlphaCandidate(
            candidate_id="p-1",
            expression="ts_rank(close, 18)",
            fingerprint="fp-p1",
        ),
        metrics={"sharpe": 1.70, "turnover": 0.25, "fitness": 1.5},
        evaluation=EvaluationDecision(
            candidate_id="p-1",
            policy_version="p1",
            passed=True,
        ),
    )
    exp2 = CandidateExperiment(
        experiment_id="exp-p2",
        candidate=AlphaCandidate(
            candidate_id="p-2",
            expression="ts_rank(close, 22)",
            fingerprint="fp-p2",
        ),
        metrics={"sharpe": 0.50, "turnover": 0.25, "fitness": 0.3},
        evaluation=EvaluationDecision(
            candidate_id="p-2",
            policy_version="p1",
            passed=False,
            rejection_reasons=["LOW_SHARPE"],
        ),
    )

    report = analyzer.analyze(
        candidate_id="base-cand",
        base_expression="ts_rank(close, 20)",
        test_type=RobustnessTestType.PARAMETER_PERTURBATION,
        experiments=[exp1, exp2],
        total_trials=10,
        all_trial_sharpes=[1.80, 1.70, 0.50],
    )

    assert report.parameter_cliff_detected is True
    assert report.status == RobustnessStatus.FRAGILE
    assert "PARAMETER_CLIFF_OVERFIT" in report.failure_patterns


# ==============================================================================
# 4. Promotion Gate Pipeline with DSR & Robustness Checks
# ==============================================================================
def test_promotion_policy_rejects_on_low_dsr() -> None:
    """Promotion decision should reject if DSR < min_deflated_sharpe_ratio."""
    policy = AlphaPromotionPolicy(
        min_sharpe=1.25,
        min_deflated_sharpe_ratio=0.85,
        require_robustness=True,
    )
    cand = AlphaCandidate(
        candidate_id="c1", expression="rank(close)", fingerprint="fp1"
    )
    eval_dec = EvaluationDecision(
        candidate_id="c1",
        policy_version="v1",
        passed=True,
        scorecard={"sharpe": 1.35, "turnover": 0.3, "fitness": 1.1},
        provenance=EvidenceProvenance.AUTHORITATIVE,
        metrics_source="worldquant_api",
        fitness_mode=FitnessMode.EMPIRICAL,
        metric_sets={"train": {"sharpe": 1.35}, "test": {"sharpe": 1.20}},
        train_dataset_id="train-dsr-c1",
        test_dataset_id="test-dsr-c1",
    )
    # Robustness report passes on pass_rate but fails DSR due to 1000 prior trials
    report = RobustnessReport(
        candidate_id="c1",
        test_type=RobustnessTestType.DECAY,
        base_expression="rank(close)",
        passed=True,
        status=RobustnessStatus.ROBUST,
        configurations_tested=4,
        passed_count=4,
        failed_count=0,
        pass_rate=1.0,
        deflated_sharpe_ratio=0.62,  # Low DSR!
        parameter_cliff_detected=False,
        confidence=0.85,
        details={},
    )
    port = PortfolioAssessment(
        candidate_id="c1",
        expression="rank(close)",
        is_structurally_novel=True,
        structural_novelty_score=0.9,
    )

    decision = policy.evaluate_promotion(
        candidate=cand,
        evaluation=eval_dec,
        robustness=report,
        portfolio=port,
    )
    assert decision.promoted is False
    assert any("DSR_BELOW_MIN" in r for r in decision.rejection_reasons)


def test_promotion_policy_rejects_on_parameter_cliff() -> None:
    """Promotion decision should reject if a parameter cliff is detected."""
    policy = AlphaPromotionPolicy(
        min_sharpe=1.25,
        require_robustness=True,
    )
    cand = AlphaCandidate(
        candidate_id="c2",
        expression="ts_rank(close, 20)",
        fingerprint="fp2",
    )
    eval_dec = EvaluationDecision(
        candidate_id="c2",
        policy_version="v1",
        passed=True,
        scorecard={"sharpe": 1.65, "turnover": 0.2, "fitness": 1.5},
        provenance=EvidenceProvenance.AUTHORITATIVE,
        metrics_source="worldquant_api",
        fitness_mode=FitnessMode.EMPIRICAL,
        metric_sets={"train": {"sharpe": 1.65}, "test": {"sharpe": 1.45}},
        train_dataset_id="train-dsr-c2",
        test_dataset_id="test-dsr-c2",
    )
    report = RobustnessReport(
        candidate_id="c2",
        test_type=RobustnessTestType.PARAMETER_PERTURBATION,
        base_expression="ts_rank(close, 20)",
        passed=False,
        status=RobustnessStatus.FRAGILE,
        configurations_tested=4,
        passed_count=2,
        failed_count=2,
        pass_rate=0.5,
        deflated_sharpe_ratio=0.92,
        parameter_cliff_detected=True,
        confidence=0.85,
        details={},
    )
    port = PortfolioAssessment(
        candidate_id="c2",
        expression="ts_rank(close, 20)",
        is_structurally_novel=True,
        structural_novelty_score=0.8,
    )

    decision = policy.evaluate_promotion(
        candidate=cand,
        evaluation=eval_dec,
        robustness=report,
        portfolio=port,
    )
    assert decision.promoted is False
    assert any(
        "PARAMETER_CLIFF" in r or "ROBUSTNESS_FAILED" in r
        for r in decision.rejection_reasons
    )


def test_robustness_analyzer_accepts_variants_within_drop_tolerance() -> None:
    """Verify that parameter perturbation variants with moderate drop (e.g. 1.17 from 1.29, <30% drop)
    are treated as passing the robustness sensitivity test and validated as ROBUST.
    """
    analyzer = RobustnessAnalyzer()
    base_expr = "group_neutralize(signed_power(ts_decay_linear(winsorize(close), 8), 1.3), subindustry)"

    # Variant 1: Lookback perturbed (+20%), Sharpe 1.17 (drop from 1.29 is 9.3% <= 30%)
    exp1 = CandidateExperiment(
        candidate=AlphaCandidate(
            candidate_id="cand-base-is-passed_p-lb-151",
            expression=base_expr,
            fingerprint="fp-p1",
        ),
        experiment_id="exp-p-151",
        metrics={"sharpe": 1.17, "fitness": 1.02, "turnover": 0.136},
        evaluation=EvaluationDecision(
            candidate_id="cand-base-is-passed_p-lb-151",
            policy_version="strict-is-v1",
            passed=False,  # Failed absolute 1.25 hurdle
            scorecard={"sharpe": 1.17, "fitness": 1.02},
            rejection_reasons=["THRESHOLD_FAILED:sharpe"],
        ),
    )

    # Variant 2: Lookback perturbed (-20%), Sharpe 1.22 (drop from 1.29 is 5.4% <= 30%)
    exp2 = CandidateExperiment(
        candidate=AlphaCandidate(
            candidate_id="cand-base-is-passed_p-lb-101",
            expression=base_expr,
            fingerprint="fp-p2",
        ),
        experiment_id="exp-p-101",
        metrics={"sharpe": 1.22, "fitness": 1.08, "turnover": 0.142},
        evaluation=EvaluationDecision(
            candidate_id="cand-base-is-passed_p-lb-101",
            policy_version="strict-is-v1",
            passed=False,  # Failed absolute 1.25 hurdle
            scorecard={"sharpe": 1.22, "fitness": 1.08},
            rejection_reasons=["THRESHOLD_FAILED:sharpe"],
        ),
    )

    report = analyzer.analyze(
        candidate_id="cand-base-is-passed",
        base_expression=base_expr,
        test_type=RobustnessTestType.PARAMETER_PERTURBATION,
        experiments=[exp1, exp2],
        base_sharpe=1.29,
        max_drop_tolerance=0.30,
        total_trials=2,
    )

    assert report.passed is True
    assert report.status == RobustnessStatus.ROBUST
    assert report.pass_rate == 1.0
    assert report.parameter_cliff_detected is False


# ==============================================================================
# 6. RobustnessService Explicit-Only Suite Generation Tests
# ==============================================================================
def test_generate_decay_suite_fails_closed_when_windows_omitted() -> None:
    """generate_decay_suite returns empty list when windows are omitted or empty."""
    catalog = default_catalog()
    service = RobustnessService(catalog=catalog)
    cand = AlphaCandidate(
        candidate_id="c-decay",
        expression="rank(close)",
        fingerprint="fp-decay",
    )

    # 1. Omitted windows (default None)
    assert service.generate_decay_suite(cand) == []
    # 2. Explicit None
    assert service.generate_decay_suite(cand, windows=None) == []
    # 3. Empty sequences
    assert service.generate_decay_suite(cand, windows=[]) == []
    assert service.generate_decay_suite(cand, windows=()) == []


def test_generate_decay_suite_with_explicit_windows() -> None:
    """generate_decay_suite generates variants when explicit windows are provided."""
    catalog = default_catalog()
    service = RobustnessService(catalog=catalog)
    cand = AlphaCandidate(
        candidate_id="c-decay",
        expression="rank(close)",
        fingerprint="fp-decay",
    )

    variants = service.generate_decay_suite(cand, windows=(3, 5, 10))
    assert len(variants) == 3
    assert all("rank(close)" in v.expression for v in variants)
    assert all(v.candidate_id.startswith("c-decay-decay-") for v in variants)
    # Check that each explicit window is present in generated expressions
    expr_text = " ".join(v.expression for v in variants)
    assert ",3)" in expr_text or ", 3)" in expr_text
    assert ",5)" in expr_text or ", 5)" in expr_text
    assert ",10)" in expr_text or ", 10)" in expr_text


def test_generate_neutralization_suite_fails_closed_when_groups_omitted() -> None:
    """generate_neutralization_suite returns empty list when groups are omitted or empty."""
    catalog = default_catalog()
    service = RobustnessService(catalog=catalog)
    cand = AlphaCandidate(
        candidate_id="c-neut",
        expression="rank(close)",
        fingerprint="fp-neut",
    )

    # 1. Omitted groups (default None)
    assert service.generate_neutralization_suite(cand) == []
    # 2. Explicit None
    assert service.generate_neutralization_suite(cand, groups=None) == []
    # 3. Empty sequences / string
    assert service.generate_neutralization_suite(cand, groups=[]) == []
    assert service.generate_neutralization_suite(cand, groups=()) == []
    assert service.generate_neutralization_suite(cand, groups="") == []


def test_generate_neutralization_suite_with_explicit_groups() -> None:
    """generate_neutralization_suite generates variants when explicit groups are provided."""
    catalog = default_catalog()
    service = RobustnessService(catalog=catalog)
    cand = AlphaCandidate(
        candidate_id="c-neut",
        expression="rank(close)",
        fingerprint="fp-neut",
    )

    variants = service.generate_neutralization_suite(
        cand, groups=("subindustry", "sector")
    )
    assert len(variants) == 2
    assert all("rank(close)" in v.expression for v in variants)
    assert all(v.candidate_id.startswith("c-neut-neut-") for v in variants)
    assert any("subindustry" in v.expression for v in variants)
    assert any("sector" in v.expression for v in variants)


def test_generate_full_suite_explicit_behavior() -> None:
    """generate_full_suite respects explicit windows/groups and fails closed for omitted ones."""
    catalog = default_catalog()
    service = RobustnessService(catalog=catalog)
    cand = AlphaCandidate(
        candidate_id="c-full",
        expression="ts_rank(close, 20)",
        fingerprint="fp-full",
    )

    # When windows and groups omitted, only perturbation variants are returned
    variants_default = service.generate_full_suite(cand)
    assert len(variants_default) > 0
    assert all("p-" in v.candidate_id for v in variants_default)
    assert not any("decay" in v.candidate_id for v in variants_default)
    assert not any("neut" in v.candidate_id for v in variants_default)

    # When explicit windows and groups are provided, decay and neutralization are included
    variants_explicit = service.generate_full_suite(
        cand, windows=(5, 10), groups=("subindustry",)
    )
    assert any("decay" in v.candidate_id for v in variants_explicit)
    assert any("neut" in v.candidate_id for v in variants_explicit)
    assert any("p-" in v.candidate_id for v in variants_explicit)
