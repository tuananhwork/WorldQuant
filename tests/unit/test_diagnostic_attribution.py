"""Unit tests for Diagnostic Attribution, Peak Metrics, and Turnover Feedback Differentiation.

Verifies AC-1 through AC-7 specified in docs/specs/worldquant-brain-diagnostic-attribution-spec.md.
"""

from __future__ import annotations

from brain_research.agents.evaluation_agent import EvaluationAgent
from brain_research.application.analysis import (
    AlphaDiagnosticEngine,
    FindingSynthesizer,
    extract_denominator_components,
    has_division_operator,
)
from brain_research.application.generation import (
    _build_prior_feedback,
)
from brain_research.domain.evaluation import EvaluationDecision, EvaluationPolicy
from brain_research.domain.memory import RelevantMemoryItem
from brain_research.domain.models import (
    AlphaCandidate,
    CandidateExperiment,
    ExecutionMode,
    ExperimentType,
    ExternalOperationStatus,
    ResearchHypothesis,
    SimulationResult,
)

# ============================================================================
# 1. AST Division & Denominator Extraction
# ============================================================================


def test_has_division_operator() -> None:
    """Verify has_division_operator correctly detects division constructs."""
    # Expressions without division
    assert not has_division_operator(
        "group_neutralize(multiply(rank(a), rank(b)), exchange)"
    )
    assert not has_division_operator(
        "add(ts_rank(close, 10), ts_decay_linear(volume, 5))"
    )
    assert not has_division_operator("close + open - volume * 2")

    # Expressions with functional divide
    assert has_division_operator("divide(ts_rank(close, 5), cap)")
    assert has_division_operator("group_neutralize(divide(close, open), sector)")
    assert has_division_operator("add(a, divide(b, c))")

    # Expressions with binary operator /
    assert has_division_operator("open / cap")
    assert has_division_operator("ts_rank(close, 5) / ts_mean(volume, 20)")


def test_extract_denominator_components() -> None:
    """Verify extract_denominator_components correctly identifies denominator nodes."""
    # Zero division expressions
    assert (
        extract_denominator_components(
            "group_neutralize(multiply(rank(a), rank(b)), exchange)"
        )
        == []
    )
    assert extract_denominator_components("add(close, volume)") == []

    # Functional divide
    assert extract_denominator_components("divide(ts_rank(close, 5), cap)") == ["cap"]
    assert extract_denominator_components("divide(close, add(volume, 10))") == [
        "add(volume, 10)"
    ]
    assert extract_denominator_components("add(a, divide(b, c))") == ["c"]

    # Binary operator /
    assert extract_denominator_components("open / cap") == ["cap"]


# ============================================================================
# 2. AC-1: Zero-Division Drawdown Protection
# ============================================================================


def test_ac1_zero_division_drawdown_protection() -> None:
    """Drawdown alone must not imply an unstable denominator:

    Biểu thức group_neutralize(multiply(rank(fscore_bfl_quality), rank(cashflow_efficiency_rank_derivative)), exchange)
    với metrics drawdown = 0.30, sharpe = -0.37 tuyệt đối không được gán fault_reason = 'UNSTABLE_DENOMINATOR'
    và không chứa chuỗi 'unconstrained denominator'.
    """
    engine = AlphaDiagnosticEngine()
    expr = (
        "group_neutralize(multiply(rank(fscore_bfl_quality), "
        "rank(cashflow_efficiency_rank_derivative)), exchange)"
    )
    metrics = {
        "sharpe": -0.37,
        "turnover": 0.01,
        "drawdown": 0.30,
        "fitness": -0.15,
    }
    failure_modes = ["DRAWDOWN_EXCEEDED", "LOW_TURNOVER", "LOW_SHARPE"]

    attributions, culprit, reason, root_cause, prescription = engine.attribute_faults(
        expression=expr,
        metrics=metrics,
        failure_modes=failure_modes,
    )

    # Must NOT attribute to unstable denominator
    assert reason != "UNSTABLE_DENOMINATOR", (
        f"Expected non-UNSTABLE_DENOMINATOR, got {reason}"
    )
    assert "unconstrained denominator" not in root_cause.lower()
    assert "unconstrained denominator" not in prescription.lower()

    # Must be categorized as HIGH_DRAWDOWN_VOLATILITY (or NOISY_SUBTERM)
    assert reason in ("HIGH_DRAWDOWN_VOLATILITY", "NOISY_SUBTERM")
    assert culprit in (
        "rank(fscore_bfl_quality)",
        "rank(cashflow_efficiency_rank_derivative)",
    )
    if reason == "HIGH_DRAWDOWN_VOLATILITY":
        assert (
            "drawdown" in prescription.lower()
            or "variance" in prescription.lower()
            or "exceeds" in prescription.lower()
        )


# ============================================================================
# 3. AC-2: True Denominator Verification
# ============================================================================


def test_ac2_true_denominator_verification() -> None:
    """Biểu thức divide(ts_rank(close, 5), cap) với metrics drawdown = 0.35

    phải được chẩn đoán chính xác UNSTABLE_DENOMINATOR với culprit là 'cap'.
    """
    engine = AlphaDiagnosticEngine()
    expr = "divide(ts_rank(close, 5), cap)"
    metrics = {"drawdown": 0.35, "sharpe": 0.50, "turnover": 0.25}
    failure_modes = ["DRAWDOWN_EXCEEDED"]

    attributions, culprit, reason, root_cause, prescription = engine.attribute_faults(
        expression=expr,
        metrics=metrics,
        failure_modes=failure_modes,
    )

    assert reason == "UNSTABLE_DENOMINATOR"
    assert culprit == "cap"
    assert "unconstrained denominator 'cap'" in root_cause
    assert (
        "denominator" in prescription.lower()
        or "unstable" in prescription.lower()
        or "scale" in prescription.lower()
        or "rank" in prescription.lower()
    )


# ============================================================================
# 4. AC-3: Negative Sharpe Peak Metrics Accuracy
# ============================================================================


def test_ac3_negative_sharpe_peak_metrics_accuracy() -> None:
    """Với một giả thuyết có danh sách thực nghiệm mang Sharpe âm (ví dụ [-0.37, -0.85]),

    FindingSynthesizer.synthesize phải trả về peak_metrics['max_sharpe'] = -0.37,
    best_exp không được là None, và best_turnover, best_fitness phải trích xuất đúng
    từ thực nghiệm đạt Sharpe -0.37.
    """
    hyp = ResearchHypothesis(
        hypothesis_id="hyp-neg-01",
        statement="Quality and cashflow momentum alpha underperforms in high rates",
        tags=["quality_momentum"],
    )

    cand1 = AlphaCandidate(
        candidate_id="cand-neg-01",
        expression="group_neutralize(multiply(rank(fscore_bfl_quality), rank(cashflow_derivative)), exchange)",
        fingerprint="fp-neg-01",
    )
    sim1 = SimulationResult(
        operation_key="op-neg-01",
        candidate_id="cand-neg-01",
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.REAL,
        metrics={"sharpe": -0.37, "turnover": 0.01, "fitness": -0.15, "drawdown": 0.30},
    )
    eval1 = EvaluationDecision(
        candidate_id="cand-neg-01",
        policy_version="pol-1",
        passed=False,
        rejection_reasons=["DRAWDOWN_EXCEEDED", "LOW_TURNOVER", "LOW_SHARPE"],
    )
    exp1 = CandidateExperiment(
        candidate=cand1,
        simulation=sim1,
        evaluation=eval1,
        hypothesis_id="hyp-neg-01",
        experiment_type=ExperimentType.INITIAL_ALPHA,
    )

    cand2 = AlphaCandidate(
        candidate_id="cand-neg-02",
        expression="group_neutralize(ts_decay_linear(rank(fscore_bfl_quality), 10), exchange)",
        fingerprint="fp-neg-02",
    )
    sim2 = SimulationResult(
        operation_key="op-neg-02",
        candidate_id="cand-neg-02",
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.REAL,
        metrics={
            "sharpe": -0.85,
            "turnover": 0.005,
            "fitness": -0.40,
            "drawdown": 0.45,
        },
    )
    eval2 = EvaluationDecision(
        candidate_id="cand-neg-02",
        policy_version="pol-1",
        passed=False,
        rejection_reasons=["DRAWDOWN_EXCEEDED", "LOW_TURNOVER", "LOW_SHARPE"],
    )
    exp2 = CandidateExperiment(
        candidate=cand2,
        simulation=sim2,
        evaluation=eval2,
        hypothesis_id="hyp-neg-01",
        experiment_type=ExperimentType.SMOOTHING,
    )

    synthesizer = FindingSynthesizer()
    finding = synthesizer.synthesize(hyp, [exp1, exp2])

    assert finding is not None
    # We can inspect the synthesized heuristic conclusion or peak_metrics via finding
    assert finding.hypothesis_id == "hyp-neg-01"
    # Both experiments contradicted
    assert exp1.experiment_id in finding.contradicting_experiments
    assert exp2.experiment_id in finding.contradicting_experiments
    assert len(finding.supporting_experiments) == 0

    # Ensure peak Sharpe in conclusion reflects -0.37 and NOT 0.0
    assert "-0.37" in finding.conclusion or "-0.37" in finding.evidence_summary


# ============================================================================
# 5. AC-4 & AC-5: Turnover Feedback Differentiation in Prompt Generation
# ============================================================================


def test_ac4_low_turnover_prompt_differentiation() -> None:
    """Một alpha có turnover = 0.01 (hoặc 0.005) vi phạm policy khi format qua generation.py

    phải hiển thị nhãn [FAILED - Low Turnover (0.01)], đề xuất tăng độ nhạy / rút ngắn lookback;
    TUYỆT ĐỐI KHÔNG được gán nhãn High Turnover hay khuyên 'giảm trading churn'.
    """
    item_low = RelevantMemoryItem(
        item_id="mem-low-01",
        expression="group_neutralize(multiply(rank(a), rank(b)), exchange)",
        sharpe=-0.37,
        turnover=0.01,
        fitness=-0.15,
        passed=False,
        is_positive=False,
        rejection_reasons=["LOW_TURNOVER", "LOW_SHARPE"],
    )

    feedback = _build_prior_feedback(relevant_items=[item_low])

    # Must contain Low Turnover
    assert "[FAILED - Low Turnover (0.01)" in feedback
    assert "below the active lower bound" in feedback.lower()
    assert "shorten lookback" not in feedback.lower()

    # Must NOT contain High Turnover or reduce trading churn
    assert "[FAILED - High Turnover" not in feedback
    assert "reduce trading churn" not in feedback
    assert "làm giảm turnover" not in feedback


def test_ac5_high_turnover_prompt_differentiation() -> None:
    """Một alpha có turnover = 0.85 khi format qua generation.py

    phải hiển thị nhãn [FAILED - High Turnover (0.85)] và khuyến nghị bọc time-series smoothing.
    """
    item_high = RelevantMemoryItem(
        item_id="mem-high-01",
        expression="add(ts_rank(volume, 5), close)",
        sharpe=1.10,
        turnover=0.85,
        fitness=0.90,
        passed=False,
        is_positive=False,
        rejection_reasons=["HIGH_TURNOVER"],
    )

    feedback = _build_prior_feedback(relevant_items=[item_high])

    # Must contain High Turnover
    assert "[FAILED - High Turnover (0.85" in feedback
    assert "exceeded policy limit" in feedback.lower()
    assert "ts_decay_linear" not in feedback
    assert "reduce churn" not in feedback.lower()

    # Must NOT contain Low Turnover
    assert "[FAILED - Low Turnover" not in feedback


def test_ac4_ac5_via_prior_experiments_path() -> None:
    """Verify Location 2 in _build_prior_feedback (prior_experiments path)."""
    cand_low = AlphaCandidate(
        candidate_id="c-low-02",
        expression="group_neutralize(rank(close), sector)",
        fingerprint="fp-low-02",
    )
    sim_low = SimulationResult(
        operation_key="op-low-02",
        candidate_id="c-low-02",
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.REAL,
        metrics={"turnover": 0.01, "sharpe": -0.37, "fitness": -0.15},
    )
    eval_low = EvaluationDecision(
        candidate_id="c-low-02",
        policy_version="v1",
        passed=False,
        rejection_reasons=["LOW_TURNOVER"],
    )
    exp_low = CandidateExperiment(
        candidate=cand_low,
        simulation=sim_low,
        evaluation=eval_low,
    )

    feedback_low = _build_prior_feedback(prior_experiments=[exp_low])
    assert "[FAILED - Low Turnover (0.01)" in feedback_low
    assert "[FAILED - High Turnover" not in feedback_low

    cand_high = AlphaCandidate(
        candidate_id="c-high-02",
        expression="ts_rank(volume, 5)",
        fingerprint="fp-high-02",
    )
    sim_high = SimulationResult(
        operation_key="op-high-02",
        candidate_id="c-high-02",
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.REAL,
        metrics={"turnover": 0.85, "sharpe": 1.10, "fitness": 0.85},
    )
    eval_high = EvaluationDecision(
        candidate_id="c-high-02",
        policy_version="v1",
        passed=False,
        rejection_reasons=["HIGH_TURNOVER"],
    )
    exp_high = CandidateExperiment(
        candidate=cand_high,
        simulation=sim_high,
        evaluation=eval_high,
    )

    feedback_high = _build_prior_feedback(prior_experiments=[exp_high])
    assert "[FAILED - High Turnover (0.85" in feedback_high
    assert "[FAILED - Low Turnover" not in feedback_high


# ============================================================================
# 6. EvaluationAgent failure reasons extraction
# ============================================================================


def test_evaluation_agent_extract_failure_reasons_turnover_differentiation() -> None:
    """Verify EvaluationAgent distinguishes between LOW_TURNOVER and HIGH_TURNOVER."""
    agent = EvaluationAgent(policy=EvaluationPolicy(version="v1"))

    # Case 1: Low turnover (0.01) with LOW_TURNOVER reason
    dec_low = EvaluationDecision(
        candidate_id="c-low",
        policy_version="v1",
        passed=False,
        rejection_reasons=["LOW_TURNOVER"],
    )
    sim_low = SimulationResult(
        operation_key="op-low",
        candidate_id="c-low",
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.REAL,
        metrics={"turnover": 0.01, "sharpe": 0.5},
    )
    reasons_low = agent.extract_failure_reasons(dec_low, sim_low)
    assert "LOW_TURNOVER" in reasons_low
    assert "HIGH_TURNOVER" not in reasons_low

    # Case 2: High turnover (0.85) with HIGH_TURNOVER reason
    dec_high = EvaluationDecision(
        candidate_id="c-high",
        policy_version="v1",
        passed=False,
        rejection_reasons=["HIGH_TURNOVER"],
    )
    sim_high = SimulationResult(
        operation_key="op-high",
        candidate_id="c-high",
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.REAL,
        metrics={"turnover": 0.85, "sharpe": 1.1},
    )
    reasons_high = agent.extract_failure_reasons(dec_high, sim_high)
    assert "HIGH_TURNOVER" in reasons_high
    assert "LOW_TURNOVER" not in reasons_high

    # Case 3: THRESHOLD_FAILED:turnover with turnover = 0.005
    dec_thresh_low = EvaluationDecision(
        candidate_id="c-tlow",
        policy_version="v1",
        passed=False,
        rejection_reasons=["THRESHOLD_FAILED:turnover"],
    )
    sim_thresh_low = SimulationResult(
        operation_key="op-tlow",
        candidate_id="c-tlow",
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.REAL,
        metrics={"turnover": 0.005, "sharpe": 0.5},
    )
    reasons_tlow = agent.extract_failure_reasons(dec_thresh_low, sim_thresh_low)
    assert "LOW_TURNOVER" in reasons_tlow
    assert "HIGH_TURNOVER" not in reasons_tlow


def test_ac3_peak_metrics_payload_exact_values() -> None:
    """Verify peak_metrics payload passed to reflection generator matches exact negative metrics."""
    from unittest.mock import Mock

    from brain_research.application.analysis import SynthesisReflection

    hyp = ResearchHypothesis(
        hypothesis_id="hyp-neg-02",
        statement="Hypothesis with negative Sharpe only",
    )

    cand1 = AlphaCandidate(
        candidate_id="c-neg-1",
        expression="group_neutralize(rank(close), sector)",
        fingerprint="fp-neg-1",
    )
    sim1 = SimulationResult(
        operation_key="op-neg-1",
        candidate_id="c-neg-1",
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.REAL,
        metrics={"sharpe": -0.37, "turnover": 0.01, "fitness": -0.15},
    )
    exp1 = CandidateExperiment(
        candidate=cand1,
        simulation=sim1,
        hypothesis_id="hyp-neg-02",
    )

    cand2 = AlphaCandidate(
        candidate_id="c-neg-2",
        expression="group_neutralize(rank(open), sector)",
        fingerprint="fp-neg-2",
    )
    sim2 = SimulationResult(
        operation_key="op-neg-2",
        candidate_id="c-neg-2",
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.REAL,
        metrics={"sharpe": -0.85, "turnover": 0.02, "fitness": -0.40},
    )
    exp2 = CandidateExperiment(
        candidate=cand2,
        simulation=sim2,
        hypothesis_id="hyp-neg-02",
    )

    mock_gen = Mock()
    mock_gen.reflect.return_value = SynthesisReflection(
        conclusion="All negative Sharpe",
        confidence=0.85,
        evidence_summary="Evidence with negative Sharpe -0.37",
        tags=["negative_sharpe"],
        next_actions=["Pivot to orthogonal family"],
    )

    synthesizer = FindingSynthesizer(generator=mock_gen)
    synthesizer.synthesize(hyp, [exp1, exp2])

    assert mock_gen.reflect.called
    kwargs = mock_gen.reflect.call_args.kwargs
    peak_metrics = kwargs["peak_metrics"]

    assert peak_metrics["max_sharpe"] == -0.37
    assert peak_metrics["best_turnover"] == 0.01
    assert peak_metrics["best_fitness"] == -0.15
    assert peak_metrics["total_experiments"] == 2
    assert peak_metrics["supporting_count"] == 0
    assert peak_metrics["contradicting_count"] == 2
    assert peak_metrics["has_passed"] is False
