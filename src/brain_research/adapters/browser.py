"""Safe browser adapter primitives and deterministic test doubles."""

from __future__ import annotations

import time
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextvars import copy_context
from threading import RLock
from typing import Any

from brain_research.application.contracts import (
    BrowserAdapter,
    BrowserOperationTimeoutError,
    SubmissionStore,
)
from brain_research.application.tracing import LangfuseTracer
from brain_research.domain.models import (
    DEFAULT_SIMULATION_SETTINGS,
    AlphaCandidate,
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
        simulation_delay_seconds: float = 0.0,
    ) -> None:
        self.simulation_result = simulation_result
        self.submit_result = submit_result
        self.simulation_timeout = simulation_timeout
        self.submit_timeout = submit_timeout
        self.simulation_delay_seconds = simulation_delay_seconds
        self.simulation_calls = 0
        self.submit_calls = 0
        self.check_submission_calls = 0
        self.check_submission_result: dict[str, Any] | None = None
        self._count_lock = RLock()

    def simulate(self, request: SimulationRequest) -> SimulationResult:
        with LangfuseTracer.trace_span(
            "brain_api:submit_simulation",
            input_data={
                "candidate_id": request.candidate_id,
                "operation_key": request.operation_key,
                "expression": request.expression,
                "settings": request.settings,
            },
            error_output=lambda exc: {
                "candidate_id": request.candidate_id,
                "operation_key": request.operation_key,
                "status": "FAILED",
                "error_type": type(exc).__name__,
            },
        ) as obs:
            with self._count_lock:
                self.simulation_calls += 1
            if self.simulation_delay_seconds > 0:
                time.sleep(self.simulation_delay_seconds)
            if self.simulation_timeout:
                raise BrowserOperationTimeoutError(request.operation_key)
            if self.simulation_result is not None:
                sim_res = self.simulation_result.model_copy(
                    update={
                        "operation_key": request.operation_key,
                        "candidate_id": request.candidate_id,
                    }
                )
            else:
                sim_res = SimulationResult(
                    operation_key=request.operation_key,
                    candidate_id=request.candidate_id,
                    status=ExternalOperationStatus.SUCCEEDED,
                    execution_mode=ExecutionMode.SIMULATED,
                    external_id=f"sim-{request.operation_key}",
                    metrics={"sharpe": 0.0},
                )
            with LangfuseTracer.trace_span(
                "brain_api:poll_simulation",
                input_data={
                    "candidate_id": request.candidate_id,
                    "operation_key": request.operation_key,
                    "simulation_id": sim_res.external_id,
                },
                error_output=lambda exc: {
                    "candidate_id": request.candidate_id,
                    "operation_key": request.operation_key,
                    "simulation_id": sim_res.external_id,
                    "status": "FAILED",
                    "error_type": type(exc).__name__,
                },
            ) as poll_obs:
                if poll_obs is not None and hasattr(poll_obs, "update"):
                    try:
                        poll_obs.update(
                            output={
                                "status": sim_res.status.value
                                if hasattr(sim_res.status, "value")
                                else str(sim_res.status),
                                "external_id": sim_res.external_id,
                            }
                        )
                    except Exception:
                        pass
            if obs is not None and hasattr(obs, "update"):
                try:
                    obs.update(output={
                        "status": sim_res.status.value if hasattr(sim_res.status, "value") else str(sim_res.status),
                        "external_id": sim_res.external_id,
                        "metrics": sim_res.metrics,
                    })
                except Exception:
                    pass
            return sim_res

    def simulate_batch(
        self,
        requests_or_candidates: Sequence[SimulationRequest | AlphaCandidate],
        settings: dict[str, Any] | None = None,
        max_concurrency: int | None = None,
        *,
        max_workers: int | None = None,
    ) -> list[SimulationResult]:
        if not requests_or_candidates:
            return []

        requests: list[SimulationRequest] = []
        for item in requests_or_candidates:
            if isinstance(item, SimulationRequest):
                requests.append(item)
            elif isinstance(item, AlphaCandidate):
                requests.append(
                    SimulationRequest(
                        operation_key=f"op-{item.candidate_id}",
                        candidate_id=item.candidate_id,
                        expression=item.expression,
                        settings=settings or dict(DEFAULT_SIMULATION_SETTINGS),
                    )
                )
            else:
                requests.append(item)

        concurrency = max_concurrency or max_workers or 5
        concurrency = max(1, min(concurrency, len(requests)))

        if len(requests) == 1 or concurrency == 1:
            return [self.simulate(req) for req in requests]

        results: list[SimulationResult | None] = [None] * len(requests)
        with ThreadPoolExecutor(max_workers=concurrency) as executor:
            parent_context = copy_context()
            future_to_idx = {
                executor.submit(parent_context.copy().run, self.simulate, req): idx
                for idx, req in enumerate(requests)
            }
            for future in as_completed(future_to_idx):
                idx = future_to_idx[future]
                results[idx] = future.result()

        return [r for r in results if r is not None]

    def check_submission(
        self,
        alpha_id: str,
        client: Any = None,
        poll_pending: bool = True,
        timeout: float | None = None,
        poll_interval: float = 3.0,
    ) -> dict[str, Any]:
        with LangfuseTracer.trace_span(
            "brain_api:check_submission",
            input_data={"alpha_id": alpha_id, "poll_pending": poll_pending},
        ) as check_obs:
            self.check_submission_calls += 1
            if self.check_submission_result is not None:
                result = self.check_submission_result
            else:
                result = {
                    "is": {
                        "checks": [
                            {"name": "LOW_SHARPE", "result": "PASS"},
                            {"name": "LOW_FITNESS", "result": "PASS"},
                            {"name": "LOW_TURNOVER", "result": "PASS"},
                            {"name": "HIGH_TURNOVER", "result": "PASS"},
                            {"name": "CONCENTRATED_WEIGHT", "result": "PASS"},
                            {"name": "LOW_SUB_UNIVERSE_SHARPE", "result": "PASS"},
                            {"name": "SELF_CORRELATION", "result": "PASS"},
                            {"name": "MATCHES_COMPETITION", "result": "PASS"},
                        ]
                    }
                }
            if check_obs is not None and hasattr(check_obs, "update"):
                try:
                    checks = (result.get("is", {}) or {}).get("checks", [])
                    check_obs.update(
                        output={
                            "status": "COMPLETED",
                            "check_count": len(checks) if isinstance(checks, list) else 0,
                        }
                    )
                except Exception:
                    pass
            return result

    def submit(self, request: SubmissionRequest) -> SubmissionRecord:
        with LangfuseTracer.trace_span(
            "brain_api:submit_alpha",
            input_data={
                "candidate_id": request.candidate_id,
                "operation_key": request.operation_key,
                "alpha_id": request.alpha_id,
                "expression": request.expression,
            },
            error_output=lambda exc: {
                "operation_key": request.operation_key,
                "status": "FAILED",
                "error_type": type(exc).__name__,
            },
        ) as submit_obs:
            self.submit_calls += 1
            if self.submit_timeout:
                raise BrowserOperationTimeoutError(request.operation_key)
            if self.submit_result is not None:
                result = self.submit_result
            else:
                result = SubmissionRecord(
                    operation_key=request.operation_key,
                    candidate_id=request.candidate_id,
                    candidate_fingerprint=request.candidate_fingerprint,
                    request_hash="fixture-request-hash",
                    status=SubmissionStatus.SUCCEEDED,
                    external_id=f"alpha-{request.operation_key}",
                    evidence_refs=[f"fixture://submission/{request.operation_key}"],
                )
            if submit_obs is not None and hasattr(submit_obs, "update"):
                try:
                    submit_obs.update(
                        output={
                            "operation_key": result.operation_key,
                            "status": result.status.value,
                            "external_id": result.external_id,
                            "evidence_ref_count": len(result.evidence_refs),
                        }
                    )
                except Exception:
                    pass
            return result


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
            aid = rec.alpha_id or rec.external_id or rec.candidate_id or rec.operation_key
            expr = rec.expression or ""
            rets: list[float] = []
            if hasattr(rec, "pnl_series") and rec.pnl_series:
                rets = list(rec.pnl_series)
            elif hasattr(rec, "returns_series") and rec.returns_series:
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
