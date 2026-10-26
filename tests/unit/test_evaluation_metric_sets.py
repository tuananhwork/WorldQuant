"""Unit tests for simulation metric sets normalization and holdout evaluation."""

from __future__ import annotations

from brain_research.domain.evaluation_submission import (
    EvaluationPolicy,
    evaluate_simulation,
    evaluate_submission_qualification,
)
from brain_research.domain.models_core import (
    EvidenceProvenance,
    ExecutionMode,
    ExternalOperationStatus,
    FitnessMode,
)
from brain_research.domain.models_execution import (
    SimulationResult,
    normalize_metric_sets,
)


def test_negative_sharpe_does_not_auto_invert_without_explicit_policy() -> None:
    decision = evaluate_simulation(
        candidate_id="cand-no-invert",
        metrics={"sharpe": -1.5, "fitness": -1.0},
        policy=EvaluationPolicy(version="no-invert", min_sharpe=1.0, min_fitness=0.8),
        expression="custom_signal",
    )
    assert decision.passed is False
    assert decision.can_invert is False
    assert decision.inverted_expression is None


def test_negative_sharpe_inverts_with_explicit_policy() -> None:
    decision = evaluate_simulation(
        candidate_id="cand-invert",
        metrics={"sharpe": -1.5, "fitness": -1.0},
        policy=EvaluationPolicy(
            version="invert", min_sharpe=1.0, min_fitness=0.8, allow_auto_inversion=True
        ),
        expression="custom_signal",
    )
    assert decision.passed is True
    assert decision.can_invert is True
    assert decision.inverted_expression == "multiply(custom_signal, -1)"


def test_normalize_metric_sets_from_top_level_metrics():
    metrics = {"sharpe": 1.5, "fitness": 1.2, "turnover": 0.15}
    clean_metrics, clean_sets = normalize_metric_sets(metrics=metrics)

    assert clean_metrics == metrics
    assert clean_sets["train"] == metrics
    assert clean_sets["test"] == metrics
    assert clean_sets["is"] == metrics
    assert clean_sets["os"] == metrics


def test_normalize_metric_sets_from_is_os_aliases():
    raw_sets = {
        "is": {"sharpe": 1.8, "fitness": 1.5},
        "os": {"sharpe": 1.4, "fitness": 1.1},
    }
    clean_metrics, clean_sets = normalize_metric_sets(metric_sets=raw_sets)

    assert clean_metrics == {"sharpe": 1.8, "fitness": 1.5}
    assert clean_sets["train"] == {"sharpe": 1.8, "fitness": 1.5}
    assert clean_sets["test"] == {"sharpe": 1.4, "fitness": 1.1}
    assert clean_sets["is"] == {"sharpe": 1.8, "fitness": 1.5}
    assert clean_sets["os"] == {"sharpe": 1.4, "fitness": 1.1}


def test_simulation_result_auto_populates_test_metric_sets():
    sim = SimulationResult(
        operation_key="test:op:1",
        candidate_id="cand-1",
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.SIMULATED,
        metrics={"sharpe": 1.75, "fitness": 1.4},
    )

    assert "train" in sim.metric_sets
    assert "test" in sim.metric_sets
    assert sim.metric_sets["train"]["sharpe"] == 1.75
    assert sim.metric_sets["test"]["sharpe"] == 1.75


def test_evaluate_simulation_holdout_v2_with_derived_test_metrics():
    policy = EvaluationPolicy(
        version="evaluation-holdout-v2",
        min_sharpe=1.2,
        min_fitness=1.0,
        min_test_sharpe=1.0,
        min_test_fitness=0.8,
        max_train_test_sharpe_gap=0.5,
        require_metrics=["sharpe", "fitness"],
        require_metric_sets=["train", "test"],
    )

    decision = evaluate_simulation(
        candidate_id="cand-2",
        metrics={"sharpe": 1.5, "fitness": 1.2},
        policy=policy,
    )

    assert decision.passed is True
    assert decision.rejection_reasons == []
    assert decision.scorecard["sharpe"] == 1.5
    assert decision.scorecard["train.sharpe"] == 1.5
    assert decision.scorecard["test.sharpe"] == 1.5


def test_evaluate_simulation_preserves_distinct_os_metrics():
    policy = EvaluationPolicy(
        version="evaluation-holdout-v2",
        min_sharpe=1.2,
        min_fitness=1.0,
        min_test_sharpe=1.0,
        min_test_fitness=0.8,
        max_train_test_sharpe_gap=0.5,
        require_metrics=["sharpe", "fitness"],
        require_metric_sets=["train", "test"],
    )

    sim = SimulationResult(
        operation_key="test:op:3",
        candidate_id="cand-3",
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.REAL,
        metrics={"sharpe": 1.6, "fitness": 1.3},
        metric_sets={
            "is": {"sharpe": 1.6, "fitness": 1.3},
            "os": {"sharpe": 1.2, "fitness": 0.9},
        },
    )

    decision = evaluate_simulation(
        candidate_id=sim.candidate_id,
        metrics=sim.metrics,
        metric_sets=sim.metric_sets,
        policy=policy,
    )

    assert decision.passed is True
    assert decision.scorecard["train.sharpe"] == 1.6
    assert decision.scorecard["test.sharpe"] == 1.2
    assert decision.scorecard["test.fitness"] == 0.9


def test_submission_qualification_blocks_missing_test_holdout_metrics():
    sim = SimulationResult(
        operation_key="test:op:train-only",
        candidate_id="cand-train-only",
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.SIMULATED,
        metrics={"sharpe": 1.5, "fitness": 1.2},
        metric_sets={"train": {"sharpe": 1.5, "fitness": 1.2}},
    )
    # Manually pass raw metric_sets without test/os to simulate train-only result
    sim.metric_sets = {"train": {"sharpe": 1.5, "fitness": 1.2}}
    policy = EvaluationPolicy(version="v1", min_sharpe=1.0)
    reasons = evaluate_submission_qualification(
        simulation=sim, evaluation=None, policy=policy
    )
    assert "MISSING_TEST_HOLDOUT_METRICS" in reasons


def test_submission_qualification_blocks_wq_check_failed():
    sim = SimulationResult(
        operation_key="test:op:check-fail",
        candidate_id="cand-check-fail",
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.SIMULATED,
        metrics={"sharpe": 1.5, "fitness": 1.2},
        metric_sets={"is": {"sharpe": 1.5}, "os": {"sharpe": 1.2}},
        checks=[{"name": "LOW_SHARPE", "result": "FAIL"}],
    )
    policy = EvaluationPolicy(version="v1", min_sharpe=1.0, enforce_wq_checks=True)
    reasons = evaluate_submission_qualification(
        simulation=sim, evaluation=None, policy=policy
    )
    assert "WQ_CHECK_FAILED:LOW_SHARPE" in reasons


def test_submission_qualification_blocks_inferior_grade():
    sim = SimulationResult(
        operation_key="test:op:inferior",
        candidate_id="cand-inferior",
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.SIMULATED,
        metrics={"sharpe": 1.5, "fitness": 1.2},
        metric_sets={"is": {"sharpe": 1.5}, "os": {"sharpe": 1.2}},
        quality_grade="INFERIOR",
    )
    policy = EvaluationPolicy(version="v1", reject_grades=["INFERIOR"])
    reasons = evaluate_submission_qualification(
        simulation=sim, evaluation=None, policy=policy
    )
    assert "REJECTED_GRADE:INFERIOR" in reasons


def test_submission_qualification_passes_valid_holdout_and_checks():
    sim = SimulationResult(
        operation_key="test:op:valid",
        candidate_id="cand-valid",
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.SIMULATED,
        metrics={"sharpe": 1.5, "fitness": 1.2},
        metric_sets={
            "is": {"sharpe": 1.5, "fitness": 1.2},
            "os": {"sharpe": 1.2, "fitness": 1.0},
        },
        checks=[{"name": "LOW_SHARPE", "result": "PASS"}],
        quality_grade="EXCELLENT",
    )
    policy = EvaluationPolicy(version="v1", min_sharpe=1.0, enforce_wq_checks=True)
    reasons = evaluate_submission_qualification(
        simulation=sim, evaluation=None, policy=policy
    )
    assert reasons == []


def _strict_simulation(metric_sets: dict[str, dict[str, float]]) -> SimulationResult:
    return SimulationResult(
        operation_key="test:op:strict",
        candidate_id="cand-strict",
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.REAL,
        metrics={"sharpe": 1.5, "fitness": 1.2},
        metric_sets=metric_sets,
        metrics_source="worldquant_api",
        provenance=EvidenceProvenance.AUTHORITATIVE,
        fitness_mode=FitnessMode.EMPIRICAL,
        train_dataset_id="dataset-train",
        test_dataset_id="dataset-test",
    )


def test_strict_submission_rejects_absent_oos_even_with_authoritative_metrics() -> None:
    sim = _strict_simulation({})
    reasons = evaluate_submission_qualification(
        simulation=sim,
        evaluation=None,
        policy=EvaluationPolicy(version="strict"),
        strict_holdout=True,
    )
    assert "MISSING_AUTHORITATIVE_DISTINCT_HOLDOUT" in reasons


def test_strict_submission_rejects_identical_train_test_even_with_distinct_ids() -> (
    None
):
    sim = _strict_simulation(
        {
            "train": {"sharpe": 1.5, "fitness": 1.2},
            "test": {"sharpe": 1.5, "fitness": 1.2},
        }
    )
    reasons = evaluate_submission_qualification(
        simulation=sim,
        evaluation=None,
        policy=EvaluationPolicy(version="strict"),
        strict_holdout=True,
    )
    assert "MISSING_AUTHORITATIVE_DISTINCT_HOLDOUT" in reasons


def test_no_activity_is_explicitly_rejected_without_zero_fallback():
    sim = SimulationResult(
        operation_key="test:op:no-activity",
        candidate_id="cand-no-activity",
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.REAL,
        metrics={"sharpe": 0.0},
        metric_sets={"train": {"sharpe": 0.0}},
        activity_status="NO_ACTIVITY",
        activity_reason="trade_when never activated",
    )
    decision = evaluate_simulation(
        candidate_id=sim.candidate_id,
        metrics=sim.metrics,
        metric_sets=sim.metric_sets,
        policy=EvaluationPolicy(version="activity", require_metrics=["fitness"]),
        activity_status=sim.activity_status,
    )
    assert "NO_ACTIVITY" in decision.rejection_reasons
    assert "MISSING_METRIC:fitness" in decision.rejection_reasons


def test_missing_holdout_is_not_fabricated_and_requires_provenance():
    sim = SimulationResult(
        operation_key="test:op:split",
        candidate_id="cand-split",
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.SIMULATED,
        metrics={"sharpe": 1.5, "fitness": 1.0},
    )
    assert sim.holdout_is_derived is True
    assert sim.metric_sets["test"] == sim.metric_sets["train"]
    assert sim.metric_sets.get("os") is None


def test_diagnostics_preserve_concentration_and_turnover_evidence():
    sim = SimulationResult(
        operation_key="test:op:diag",
        candidate_id="cand-diag",
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.REAL,
        metrics={"sharpe": 0.2, "fitness": 0.1, "turnover": 0.0},
        concentration=0.42,
        concentration_denominator=100,
        activity_status="ACTIVE",
    )
    assert sim.concentration == 0.42
    assert sim.concentration_denominator == 100


def test_concentration_and_turnover_failures_are_independent_diagnostics():
    decision = evaluate_simulation(
        candidate_id="cand-risk",
        metrics={"sharpe": 1.5, "fitness": 1.0, "turnover": 0.0, "concentration": 0.25},
        policy=EvaluationPolicy(
            version="risk", min_turnover=0.01, max_concentration=0.10
        ),
        activity_status="ACTIVE",
        concentration=0.25,
        concentration_denominator=40,
    )
    assert "THRESHOLD_FAILED:turnover" in decision.rejection_reasons
    assert "THRESHOLD_FAILED:concentration" in decision.rejection_reasons


def test_failed_motif_feedback_is_preserved_on_rejection():
    decision = evaluate_simulation(
        candidate_id="cand-motif",
        metrics={"sharpe": 0.1},
        policy=EvaluationPolicy(version="motif", min_sharpe=1.0),
        motif_fingerprint="motif-abc",
        motif_attempts=3,
        motif_peak_metric=0.2,
    )
    assert decision.motif_fingerprint == "motif-abc"
    assert decision.motif_attempts == 3
    assert decision.motif_peak_metric == 0.2
