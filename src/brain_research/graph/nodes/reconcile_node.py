"""Reconcile node helpers split from workflow_legacy_nodes."""

from __future__ import annotations

import logging

from brain_research.domain.models_core import (
    ExternalOperationStatus,
    RunStatus,
    SubmissionStatus,
)
from brain_research.graph.events import (
    _with_event,
)
from brain_research.graph.state import (
    GraphState,
    GraphStateModel,
    make_terminal_summary,
)

logger = logging.getLogger(__name__)


def _reconcile(state: GraphState) -> GraphState:
    current = GraphStateModel.from_state(state)
    unknown_simulation = bool(
        current.simulation
        and current.simulation.status == ExternalOperationStatus.UNKNOWN_EXTERNAL_RESULT
    )
    unknown_submission = bool(
        current.submission
        and current.submission.status == SubmissionStatus.UNKNOWN_EXTERNAL_RESULT
    )
    if unknown_simulation:
        status = RunStatus.NEEDS_REVIEW
        terminal_reason = "SIMULATION_EXTERNAL_RESULT_UNKNOWN"
    elif unknown_submission:
        status = RunStatus.NEEDS_REVIEW
        terminal_reason = "SUBMISSION_EXTERNAL_RESULT_UNKNOWN"
    elif current.submission and current.submission.status == SubmissionStatus.SUCCEEDED:
        status = RunStatus.COMPLETED
        terminal_reason = "SUBMISSION_RECONCILED"
    else:
        status = current.status
        terminal_reason = None
    queue_remaining = len(current.candidate_queue)
    resumable = queue_remaining > 0
    result = _with_event(
        current,
        "reconcile",
        "STATE_RECONCILED",
        status=status.value,
        reason=terminal_reason,
        queue_remaining=queue_remaining,
        resumable=resumable,
    )
    result.update(
        {
            "status": status.value,
            "candidate_queue": [
                candidate.model_dump(mode="json")
                for candidate in current.candidate_queue
            ],
            "next_candidate_queued": current.next_candidate_queued,
        }
    )
    if status == RunStatus.NEEDS_REVIEW:
        result["graph_status"] = status.value
        result["terminal_summary"] = make_terminal_summary(
            current,
            terminal_gate="reconcile",
            terminal_reason=terminal_reason or "EXTERNAL_RESULT_UNKNOWN",
            simulation_attempted=current.simulation is not None,
            simulation_status=(
                current.simulation.status.value
                if current.simulation is not None
                else None
            ),
            evaluation_status=current.evaluation_status or "SKIPPED",
            submission_attempted=current.submission is not None,
            submission_status=(
                current.submission.status.value
                if current.submission is not None
                else "NOT_SUBMITTED"
            ),
            queue_remaining=queue_remaining,
            resumable=resumable,
        ).model_dump(mode="json")
    return result
