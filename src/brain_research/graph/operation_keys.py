"""Operation keys: _simulation_operation_key, _submission_operation_key, _simulation_request_hash, _run_budget_expired."""

from __future__ import annotations

import hashlib
import json
import logging
from datetime import timedelta

from brain_research.domain.models_core import (
    utc_now,
)
from brain_research.domain.models_execution import (
    SimulationRequest,
)
from brain_research.domain.run_state import (
    GraphStateModel,
)

logger = logging.getLogger(__name__)


def _simulation_operation_key(run_id: str, iteration_id: str, candidate_id: str) -> str:
    """Build a bounded, candidate-specific idempotency key."""

    raw = f"{run_id}:{iteration_id}:simulation:{candidate_id}"
    if len(raw) <= 256:
        return raw
    return f"simulation:{hashlib.sha256(raw.encode()).hexdigest()}"


def _submission_operation_key(run_id: str, iteration_id: str, candidate_id: str) -> str:
    """Build a bounded idempotency key for the external submit operation."""

    raw = f"{run_id}:{iteration_id}:submit:{candidate_id}"
    if len(raw) <= 256:
        return raw
    return f"submit:{hashlib.sha256(raw.encode()).hexdigest()}"


def _simulation_request_hash(request: SimulationRequest) -> str:
    """Hash the exact expression/settings intent without storing secrets."""

    payload = json.dumps(
        request.model_dump(mode="json"), sort_keys=True, separators=(",", ":")
    ).encode()
    return hashlib.sha256(payload).hexdigest()


def _cap_to_cycle(state: GraphStateModel, ceiling: int) -> int:
    """Lower ``ceiling`` to the per-cycle experiment cap when one is configured."""

    cycle_cap = state.policy.limits.max_cycle_experiments
    return min(ceiling, cycle_cap) if cycle_cap else ceiling


def _run_budget_expired(state: GraphStateModel) -> bool:
    """Return whether the immutable run duration budget has elapsed."""

    limit = state.policy.limits.max_duration_seconds
    return utc_now() > state.started_at + timedelta(seconds=limit)
