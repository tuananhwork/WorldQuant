from __future__ import annotations

from types import SimpleNamespace

from brain_research.application.service_run_loop import (
    _is_transient_infrastructure_failure,
)
from brain_research.domain.models_core import (
    INFRASTRUCTURE_FAILURE_REASON,
    RunStatus,
)


def _result(status: RunStatus, reason: str | None) -> SimpleNamespace:
    events = [{"event_type": "GENERATION_FAILED", "payload": {"reason": reason}}]
    return SimpleNamespace(status=status, audit_events=events if reason else [])


def test_failed_cycle_with_provider_timeout_is_transient() -> None:
    result = _result(RunStatus.FAILED, INFRASTRUCTURE_FAILURE_REASON)
    assert _is_transient_infrastructure_failure(result)  # type: ignore[arg-type]


def test_failed_cycle_with_contract_error_is_not_transient() -> None:
    result = _result(RunStatus.FAILED, "LLM_CONTRACT_ERROR")
    assert not _is_transient_infrastructure_failure(result)  # type: ignore[arg-type]


def test_non_failed_cycle_is_never_transient() -> None:
    result = _result(RunStatus.BLOCKED, INFRASTRUCTURE_FAILURE_REASON)
    assert not _is_transient_infrastructure_failure(result)  # type: ignore[arg-type]
