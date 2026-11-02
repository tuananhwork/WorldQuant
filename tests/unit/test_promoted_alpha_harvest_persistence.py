"""Tests for persisting promoted alphas when autonomous submit is disabled (ADR-204)."""

from unittest.mock import MagicMock

from brain_research.domain.models import (
    AlphaCandidate,
    CandidateEvaluation,
    CandidateExperiment,
    CandidateSimulation,
)
from brain_research.domain.models_core import (
    ExecutionMode,
    PolicySnapshot,
    RunStatus,
    SubmissionStatus,
)
from brain_research.domain.models_execution import SubmissionRecord
from brain_research.domain.readiness import (
    CandidateReadiness,
    CandidateReadinessDecision,
)
from brain_research.domain.run_state import GraphStateModel, initial_state
from brain_research.graph.nodes.decision_promotion import _make_submit_preflight_node


def test_submit_preflight_persists_promoted_alpha_to_store_when_autonomous_disabled() -> (
    None
):
    """Verify that when autonomous_submit_enabled is False, _submit_preflight

    persists a SubmissionRecord with status PENDING_APPROVAL into the submission store.
    """
    mock_store = MagicMock()
    mock_store.create_pending.return_value = (MagicMock(), True)

    preflight_node = _make_submit_preflight_node(submission_store=mock_store)

    raw_state = initial_state(
        run_id="run-harvest-test",
        iteration_id="iteration-3",
        workflow_mode="autonomous",
    )
    state = GraphStateModel.from_state(raw_state)

    # Policy with autonomous_submit_enabled=False
    state.policy = PolicySnapshot(
        version="runtime-test",
        submit_contract_verified=True,
        autonomous_submit_enabled=False,
    )

    candidate = AlphaCandidate(
        candidate_id="candidate-pkt-harvest-1",
        expression="group_neutralize(rank(volume), subindustry)",
        fingerprint="fp-harvest-1",
        lineage=["test"],
    )
    simulation = CandidateSimulation(
        candidate_id="candidate-pkt-harvest-1",
        operation_key="op-harvest-1",
        status="SUCCEEDED",
        alpha_id="RR6Egerd",
        execution_mode=ExecutionMode.REAL,
        metrics={"sharpe": 2.10, "fitness": 1.24, "turnover": 0.34, "returns": 0.12},
        checks=[{"name": "LOW_SHARPE", "result": "PASS"}],
    )
    evaluation = CandidateEvaluation(
        candidate_id="candidate-pkt-harvest-1",
        policy_version="runtime-test",
        passed=True,
    )
    readiness = CandidateReadinessDecision(
        candidate_id="candidate-pkt-harvest-1",
        readiness=CandidateReadiness.QUALIFIED_FOR_PROMOTION,
        promising_for_exploration=True,
        qualified_for_promotion=True,
        eligible_for_submit=False,
        reasons=["POLICY_DISABLED"],
    )

    state.candidate = candidate
    state.experiments = [
        CandidateExperiment(
            candidate=candidate, simulation=simulation, evaluation=evaluation
        )
    ]
    state.simulation = simulation
    state.evaluation = evaluation
    state.candidate_readiness = readiness

    output = preflight_node(state.model_dump())

    assert output["status"] == RunStatus.COMPLETED_WITHOUT_SUBMISSION.value
    # Crucial assertion: mock_store.create_pending must have been called with a SubmissionRecord!
    assert mock_store.create_pending.called
    saved_record = mock_store.create_pending.call_args[0][0]
    assert isinstance(saved_record, SubmissionRecord)
    assert saved_record.alpha_id == "RR6Egerd"
    assert saved_record.status == SubmissionStatus.PENDING
    assert saved_record.sharpe == 2.10
    assert saved_record.fitness == 1.24
    # The harvested candidate is recorded so later decisions never promote it again.
    assert output["harvested_candidate_ids"] == ["candidate-pkt-harvest-1"]
    # ...and marked on its experiment, which is what later harvest cycles inherit.
    assert [e["candidate_disposition"] for e in output["experiments"]] == ["HARVESTED"]
