from __future__ import annotations

from brain_research.application.evaluator import Evaluator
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
from brain_research.domain.models_execution import SimulationResult


def _policy() -> EvaluationPolicy:
    return EvaluationPolicy(
        version="holdout-provenance-regression",
        min_sharpe=1.0,
        min_fitness=0.8,
        min_test_sharpe=1.0,
        min_test_fitness=0.8,
        require_metrics=["sharpe", "fitness"],
        require_metric_sets=["train", "test"],
    )


def _derived_simulation() -> SimulationResult:
    return SimulationResult(
        operation_key="test:holdout-derived",
        candidate_id="candidate-holdout-derived",
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.REAL,
        metrics={"sharpe": 1.5, "fitness": 1.2},
        metrics_source="worldquant_api",
        provenance=EvidenceProvenance.AUTHORITATIVE,
        fitness_mode=FitnessMode.EMPIRICAL,
        train_dataset_id="train-derived",
        test_dataset_id="test-derived",
    )


def _authoritative_split_simulation() -> SimulationResult:
    return SimulationResult(
        operation_key="test:holdout-explicit",
        candidate_id="candidate-holdout-explicit",
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.REAL,
        metrics={"sharpe": 1.5, "fitness": 1.2},
        metric_sets={
            "train": {"sharpe": 1.5, "fitness": 1.2},
            "test": {"sharpe": 1.2, "fitness": 0.9},
        },
        metrics_source="worldquant_api",
        provenance=EvidenceProvenance.AUTHORITATIVE,
        fitness_mode=FitnessMode.EMPIRICAL,
        train_dataset_id="train-explicit",
        test_dataset_id="test-explicit",
    )


def test_derived_holdout_does_not_pass_evaluation_through_application_boundary() -> (
    None
):
    simulation = _derived_simulation()

    decision = Evaluator(policy=_policy()).evaluate_alpha(
        sim_result=simulation,
        candidate_id=simulation.candidate_id,
    )

    assert decision.passed is False
    assert "MISSING_AUTHORITATIVE_DISTINCT_HOLDOUT" in decision.rejection_reasons


def test_derived_holdout_without_execution_mode_is_still_rejected() -> None:
    decision = Evaluator(policy=_policy()).evaluate_alpha(
        sim_result={
            "candidate_id": "candidate-missing-execution-mode",
            "metrics": {"sharpe": 1.5, "fitness": 1.2},
            "metric_sets": {
                "train": {"sharpe": 1.5, "fitness": 1.2},
                "test": {"sharpe": 1.2, "fitness": 0.9},
            },
            "metrics_source": "worldquant_api",
            "provenance": "AUTHORITATIVE",
            "fitness_mode": "EMPIRICAL",
            "train_dataset_id": "train-derived",
            "test_dataset_id": "test-derived",
            "holdout_is_derived": True,
        },
        candidate_id="candidate-missing-execution-mode",
    )

    assert decision.passed is False
    assert "MISSING_AUTHORITATIVE_DISTINCT_HOLDOUT" in decision.rejection_reasons


def test_derived_holdout_does_not_pass_domain_evaluation() -> None:
    decision = evaluate_simulation(
        candidate_id="candidate-derived-domain",
        metrics={"sharpe": 1.5, "fitness": 1.2},
        metric_sets={
            "train": {"sharpe": 1.5, "fitness": 1.2},
            "test": {"sharpe": 1.2, "fitness": 0.9},
        },
        holdout_is_derived=True,
        policy=_policy(),
    )

    assert decision.passed is False
    assert "MISSING_AUTHORITATIVE_DISTINCT_HOLDOUT" in decision.rejection_reasons


def test_derived_holdout_does_not_pass_submission_qualification() -> None:
    simulation = _authoritative_split_simulation().model_copy(
        update={"holdout_is_derived": True}
    )

    reasons = evaluate_submission_qualification(
        simulation=simulation,
        evaluation=None,
        policy=EvaluationPolicy(version="promotion-holdout"),
        strict_holdout=True,
    )

    assert "MISSING_AUTHORITATIVE_DISTINCT_HOLDOUT" in reasons


def test_authoritative_distinct_train_test_remains_eligible() -> None:
    simulation = _authoritative_split_simulation()
    policy = _policy()

    decision = Evaluator(policy=policy).evaluate_alpha(
        sim_result=simulation,
        candidate_id=simulation.candidate_id,
    )
    reasons = evaluate_submission_qualification(
        simulation=simulation,
        evaluation=decision,
        policy=policy,
        strict_holdout=True,
    )

    assert decision.passed is True
    assert reasons == []


def test_legacy_evaluation_without_required_holdout_remains_eligible() -> None:
    decision = evaluate_simulation(
        candidate_id="candidate-legacy-no-holdout",
        metrics={"sharpe": 1.5, "fitness": 1.2},
        policy=EvaluationPolicy(
            version="legacy-no-holdout",
            min_sharpe=1.0,
            min_fitness=0.8,
            require_metrics=["sharpe", "fitness"],
        ),
    )

    assert decision.passed is True
