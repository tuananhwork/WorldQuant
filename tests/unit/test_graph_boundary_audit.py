from brain_research.domain.evaluation_submission import (
    EvaluationPolicy,
    evaluate_simulation,
)
from brain_research.domain.models_core import FailureContext


def test_failure_context_carries_observed_threshold_delta_and_quality():
    context = FailureContext(
        failure_code="THRESHOLD_FAILED:sharpe",
        span_id="span-1",
        observed_metric=0.2,
        active_threshold=0.5,
        signed_delta=-0.3,
        quality_flag="SUSPECT",
    )
    assert context.failure_code == "THRESHOLD_FAILED:sharpe"
    assert context.span_id == "span-1"
    assert context.observed_metric == 0.2
    assert context.active_threshold == 0.5
    assert context.signed_delta == -0.3
    assert context.quality_flag == "SUSPECT"


def test_suspect_extraction_never_passes_evaluation():
    policy = EvaluationPolicy(
        version="test", require_metrics=["sharpe"], min_sharpe=0.1
    )
    decision = evaluate_simulation(
        candidate_id="c1",
        metrics={"sharpe": 0.8},
        policy=policy,
        metrics_source="worldquant_api",
        quality_grade="metrics_extraction_suspect",
    )
    assert decision.passed is False
    assert "METRICS_EXTRACTION_SUSPECT" in decision.rejection_reasons
