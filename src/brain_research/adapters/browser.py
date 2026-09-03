"""Safe browser adapter primitives and deterministic test doubles."""

from __future__ import annotations

from collections.abc import Sequence
from threading import RLock
from typing import Any

from brain_research.application.contracts import (
    BrowserAdapter,
    BrowserOperationTimeoutError,
    SubmissionStore,
)
from brain_research.domain.models import (
    ExecutionMode,
    ExternalOperationStatus,
    SimulationRequest,
    SimulationResult,
    SubmissionRecord,
    SubmissionRequest,
    SubmissionStatus,
    utc_now,
)


class FixtureBrowserAdapter(BrowserAdapter):
    """Deterministic adapter used by acceptance tests and local development."""

    def __init__(
        self,
        *,
        simulation_result: SimulationResult | None = None,
        submit_result: SubmissionRecord | None = None,
        simulation_timeout: bool = False,
        submit_timeout: bool = False,
    ) -> None:
        self.simulation_result = simulation_result
        self.submit_result = submit_result
        self.simulation_timeout = simulation_timeout
        self.submit_timeout = submit_timeout
        self.simulation_calls = 0
        self.submit_calls = 0

    def simulate(self, request: SimulationRequest) -> SimulationResult:
        self.simulation_calls += 1
        if self.simulation_timeout:
            raise BrowserOperationTimeoutError(request.operation_key)
        if self.simulation_result is not None:
            return self.simulation_result.model_copy(
                update={
                    "operation_key": request.operation_key,
                    "candidate_id": request.candidate_id,
                }
            )
        return SimulationResult(
            operation_key=request.operation_key,
            candidate_id=request.candidate_id,
            status=ExternalOperationStatus.SUCCEEDED,
            execution_mode=ExecutionMode.SIMULATED,
            external_id=f"sim-{request.operation_key}",
            metrics={"sharpe": 0.0},
        )

    def simulate_batch(
        self, requests: Sequence[SimulationRequest]
    ) -> list[SimulationResult]:
        return [self.simulate(req) for req in requests]

    def submit(self, request: SubmissionRequest) -> SubmissionRecord:
        self.submit_calls += 1
        if self.submit_timeout:
            raise BrowserOperationTimeoutError(request.operation_key)
        if self.submit_result is not None:
            return self.submit_result
        return SubmissionRecord(
            operation_key=request.operation_key,
            candidate_id=request.candidate_id,
            candidate_fingerprint=request.candidate_fingerprint,
            request_hash="fixture-request-hash",
            status=SubmissionStatus.SUCCEEDED,
            external_id=f"alpha-{request.operation_key}",
            evidence_refs=[f"fixture://submission/{request.operation_key}"],
        )


class InMemorySubmissionStore(SubmissionStore):
    """Thread-safe store with the same atomic semantics as the DB repository."""

    def __init__(self) -> None:
        self._records: dict[str, SubmissionRecord] = {}
        self._lock = RLock()

    def get(self, operation_key: str) -> SubmissionRecord | None:
        with self._lock:
            return self._records.get(operation_key)

    def create_pending(self, record: SubmissionRecord) -> tuple[SubmissionRecord, bool]:
        with self._lock:
            existing = self._records.get(record.operation_key)
            if existing is not None:
                return existing, False
            self._records[record.operation_key] = record
            return record, True

    def update(
        self,
        operation_key: str,
        *,
        status: SubmissionStatus,
        external_id: str | None = None,
        evidence_refs: Sequence[str] = (),
        **kwargs: Any,
    ) -> SubmissionRecord:
        with self._lock:
            record = self._records[operation_key]
            updated = record.model_copy(
                update={
                    "status": status,
                    "external_id": external_id or record.external_id,
                    "evidence_refs": list(evidence_refs) or record.evidence_refs,
                    "updated_at": utc_now(),
                }
            )
            self._records[operation_key] = updated
            return updated

    def list_submitted(self) -> list[SubmissionRecord]:
        with self._lock:
            return [
                rec for rec in self._records.values()
                if rec.status == SubmissionStatus.SUCCEEDED
                or rec.stage == "OS"
                or rec.date_submitted is not None
            ]

    def get_submitted_alphas(self) -> list[SubmissionRecord]:
        return self.list_submitted()

    def get_signal_correlation_memory(self) -> Any:
        from brain_research.domain.portfolio import SignalCorrelationMemory

        memory = SignalCorrelationMemory()
        records = self.list_submitted()
        for rec in records:
            aid = rec.alpha_id or rec.external_id or rec.candidate_id
            expr = rec.expression or ""
            rets: list[float] = []
            if hasattr(rec, "returns_series") and rec.returns_series:
                rets = list(rec.returns_series)
            elif hasattr(rec, "returns") and isinstance(rec.returns, list):
                rets = list(rec.returns)
            elif hasattr(rec, "returns") and isinstance(rec.returns, (int, float)):
                rets = [float(rec.returns)]

            memory.add_return_vector(
                alpha_id=aid,
                expression=expr,
                returns=rets,
                submitted_at=rec.date_submitted or rec.created_at,
                status=rec.status.value if hasattr(rec.status, "value") else str(rec.status),
            )
        return memory
