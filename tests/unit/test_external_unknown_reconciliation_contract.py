from brain_research.domain.models import AlphaCandidate
from brain_research.domain.models_core import (
    ExecutionMode,
    ExternalOperationStatus,
    RunStatus,
)
from brain_research.domain.models_execution import SimulationResult
from brain_research.domain.run_state import GraphStateModel, initial_state
from brain_research.graph.nodes.reconcile_node import _reconcile


def _unknown_simulation_state() -> dict:
    state = initial_state(run_id="external-unknown-reconcile")
    state["candidate_queue"] = [
        AlphaCandidate(
            candidate_id="queued-candidate-1",
            expression="rank(volume)",
            fingerprint="queued-fingerprint-1",
        ).model_dump(mode="json"),
        AlphaCandidate(
            candidate_id="queued-candidate-2",
            expression="rank(returns)",
            fingerprint="queued-fingerprint-2",
        ).model_dump(mode="json"),
    ]
    state["next_candidate_queued"] = True
    state["status"] = RunStatus.UNKNOWN_EXTERNAL_RESULT.value
    state["graph_status"] = RunStatus.FAILED.value
    state["simulation"] = SimulationResult(
        operation_key="external-unknown-reconcile:simulation:candidate-fixture",
        candidate_id="candidate-fixture",
        status=ExternalOperationStatus.UNKNOWN_EXTERNAL_RESULT,
        execution_mode=ExecutionMode.UNKNOWN_EXTERNAL_RESULT,
        expression="rank(close)",
        error_code="SIMULATION_TIMEOUT",
    ).model_dump(mode="json")
    state["simulation_status"] = ExternalOperationStatus.UNKNOWN_EXTERNAL_RESULT.value
    return state


def test_unknown_simulation_reconciles_to_needs_review_with_terminal_contract() -> None:
    result = _reconcile(_unknown_simulation_state())

    assert result["status"] == RunStatus.NEEDS_REVIEW.value
    assert result["graph_status"] == RunStatus.NEEDS_REVIEW.value

    summary = result["terminal_summary"]
    assert summary["terminal_gate"] == "reconcile"
    assert summary["terminal_reason"] == "SIMULATION_EXTERNAL_RESULT_UNKNOWN"
    assert (
        summary["simulation_status"]
        == ExternalOperationStatus.UNKNOWN_EXTERNAL_RESULT.value
    )
    assert summary["submission_status"] == "NOT_SUBMITTED"
    assert summary["queue_remaining"] == 2
    assert summary["resumable"] is True


def test_unknown_simulation_reconciliation_preserves_queue_for_resume() -> None:
    state = _unknown_simulation_state()
    result = _reconcile(state)

    assert [item["candidate_id"] for item in result["candidate_queue"]] == [
        "queued-candidate-1",
        "queued-candidate-2",
    ]
    assert result["next_candidate_queued"] is True

    resumed_checkpoint = GraphStateModel.from_state({**state, **result})
    assert resumed_checkpoint.status is RunStatus.NEEDS_REVIEW
    assert resumed_checkpoint.graph_status == RunStatus.NEEDS_REVIEW.value
    assert resumed_checkpoint.terminal_summary is not None
    assert resumed_checkpoint.terminal_summary.queue_remaining == 2
    assert resumed_checkpoint.terminal_summary.resumable is True
    assert [item.candidate_id for item in resumed_checkpoint.candidate_queue] == [
        "queued-candidate-1",
        "queued-candidate-2",
    ]
