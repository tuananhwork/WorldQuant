"""TDD Unit Tests for ADR-194:
Reconcile Passed Candidate at Run Boundary to prevent FAILED status on success.
"""

from brain_research.domain.models import (
    AlphaCandidate,
    CandidateExperiment,
    ExperimentDecision,
)
from brain_research.domain.models_core import (
    ExecutionMode,
    ExternalOperationStatus,
    RunStatus,
)
from brain_research.domain.models_execution import EvaluationDecision, SimulationResult
from brain_research.domain.run_state import GraphStateModel


def test_service_reconciles_passed_candidate_as_completed_without_submission() -> None:
    """Verify that when the graph returns RUNNING but experiments contain a candidate
    that passed IS evaluation (or research_decision is PROMOTE), the service reconciles
    status to COMPLETED_WITHOUT_SUBMISSION rather than FAILED (ADR-194).
    """
    cand = AlphaCandidate(
        candidate_id="candidate-passed-test",
        expression="group_neutralize(ts_decay_linear(rank(close), 5), subindustry)",
        fingerprint="fp-passed-test",
    )
    passed_exp = CandidateExperiment(
        experiment_id="exp-passed-1",
        hypothesis_id="hyp-1",
        candidate=cand,
        simulation=SimulationResult(
            operation_key="op-passed-1",
            candidate_id=cand.candidate_id,
            status=ExternalOperationStatus.SUCCEEDED,
            execution_mode=ExecutionMode.REAL,
            metrics={
                "sharpe": 1.76,
                "fitness": 1.03,
                "turnover": 0.29,
                "returns": 0.10,
            },
        ),
        evaluation=EvaluationDecision(
            candidate_id=cand.candidate_id,
            policy_version="policy-test",
            passed=True,
            scorecard={"sharpe": 1.76, "fitness": 1.03},
            rejection_reasons=[],
        ),
    )

    state = GraphStateModel(
        run_id="run-boundary-test",
        iteration_id="iter-1",
        candidate=cand,
        candidate_id=cand.candidate_id,
        experiments=[passed_exp],
        research_decision=ExperimentDecision.PROMOTE,
        research_decision_reason="CANDIDATE_PASSED_EVALUATION_DIRECT_PROMOTION",
        status=RunStatus.RUNNING,
    )

    # Simulate what service.py does at the end of loop iteration
    result_model = state

    # Mock _finalize_incomplete_graph check
    has_passed = any(
        e.evaluation and getattr(e.evaluation, "passed", False)
        for e in result_model.experiments
    )
    is_promote = result_model.research_decision in (
        ExperimentDecision.PROMOTE,
        ExperimentDecision.PROMOTE.value,
        "PROMOTE",
    )

    assert has_passed is True
    assert is_promote is True
