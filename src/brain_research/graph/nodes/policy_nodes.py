"""Policy nodes helpers split from workflow."""

from __future__ import annotations

import logging

from brain_research.domain.models_core import (
    RunStatus,
)
from brain_research.graph.events import _with_event
from brain_research.graph.state import (
    GraphState,
    GraphStateModel,
)

logger = logging.getLogger(__name__)


def _load_policy(state: GraphState) -> GraphState:
    current = GraphStateModel.from_state(state)
    policy = current.policy
    result = _with_event(
        current, "load_policy", "POLICY_LOADED", policy_version=policy.version
    )
    terminal_statuses = {
        RunStatus.PAUSED.value,
        RunStatus.BLOCKED.value,
        RunStatus.NEEDS_REVIEW.value,
        RunStatus.FAILED.value,
        RunStatus.RATE_LIMITED.value,
        RunStatus.AUTH_REQUIRED.value,
        RunStatus.UNKNOWN_EXTERNAL_RESULT.value,
        RunStatus.COMPLETED.value,
    }
    status = (
        current.status.value
        if current.status.value in terminal_statuses
        else RunStatus.RUNNING.value
    )
    result.update(
        {
            "policy": policy.model_dump(mode="json"),
            "policy_version": policy.version,
            "status": status,
        }
    )
    return result
