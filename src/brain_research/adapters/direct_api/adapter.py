"""Direct HTTP API adapter for WorldQuant BRAIN simulation and catalog access."""

from __future__ import annotations

import json
import logging
import os
import re
import time
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextvars import copy_context
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx
from sqlalchemy.orm import Session

from brain_research.adapters.auth import BrainAuthSession
from brain_research.adapters.direct_api.catalog import (
    _is_rich_catalog,
    _normalize_catalog_snapshot_payload,
    _optional_text,
    enrich_catalog_operator,
)
from brain_research.adapters.direct_api.client import (
    ApiRatePacer,
    _PoolRateLimiter,
)
from brain_research.adapters.direct_api.simulation import (
    _finite_metrics,
    _metric_sets,
    _normalize_settings,
    _safe_checks,
)
from brain_research.application.artifacts import FileArtifactStore
from brain_research.application.contracts import (
    BrowserAdapter,
    BrowserAuthenticationRequiredError,
    BrowserContractError,
    BrowserOperationTimeoutError,
    LeaseRenewer,
    SimulationStore,
    SubmissionStore,
)
from brain_research.application.evaluator import (
    CorrelationFeedbackParser,
    LocalCorrelationProxy,
)
from brain_research.application.submission import request_hash
from brain_research.application.tracing import LangfuseTracer, get_active_trace_context
from brain_research.config import Settings
from brain_research.domain.alpha import BrainCatalog
from brain_research.domain.catalog_data import (
    BRAIN_FIELDS_CATALOG,
)
from brain_research.domain.models import (
    DEFAULT_SIMULATION_SETTINGS,
    AlphaCandidate,
    EvidenceProvenance,
    ExecutionMode,
    ExternalOperationStatus,
    FitnessMode,
    SimulationRequest,
    SimulationResult,
    SubmissionRecord,
    SubmissionRequest,
    SubmissionStatus,
)
from brain_research.persistence.models import KnownOsDailyPnlRecord
from brain_research.persistence.runtime import (
    EmergencyStop,
    EmergencyStopError,
    PauseControl,
    QuotaExceededError,
    QuotaGuard,
    RunPausedError,
)
from brain_research.persistence.simulation_cache import (
    SimulationCache,
    compute_ast_fingerprint,
    compute_settings_hash,
)

logger = logging.getLogger(__name__)
_BASELINE_FIELDS = {f["name"]: f for f in BRAIN_FIELDS_CATALOG}

DEFAULT_WQB_SETTINGS: dict[str, Any] = {
    "instrumentType": "EQUITY",
    "region": "USA",
    "universe": "TOP3000",
    "delay": 1,
    "decay": 6,
    "neutralization": "SUBINDUSTRY",
    "truncation": 0.08,
    "pasteurization": "ON",
    "unitHandling": "VERIFY",
    "nanHandling": "OFF",
    "maxTrade": "OFF",
    "maxPosition": "OFF",
    "language": "FASTEXPR",
    "visualization": False,
}


_MAX_SLOT_RETRIES = 6


@dataclass
class _PostRetryState:
    """Retry counters for a POST: ordinary attempts and concurrent-slot waits."""

    attempt: int = 0
    slot_retries: int = 0


class _SimulationWorker:
    """Simulates one request inside the worker pool, retrying rate limits within a time budget."""

    def __init__(self, owner: "_BatchSimulation") -> None:
        self.owner = owner
        self.adapter = owner.owner
        self.span_obs: Any = None
        self.timeout_budget = 300.0
        self.worker_deadline = 0.0
        self.max_rate_retries = 3

    def run(self, req: SimulationRequest, worker_idx: int = 0) -> SimulationResult:
        self.req = req
        if worker_idx > 0 and self.owner.stagger_step > 0:
            time.sleep(self.owner.stagger_step * worker_idx)

        with LangfuseTracer.trace_span(
            name=f"simulate_alpha:{req.candidate_id}",
            input_data={
                "candidate_id": req.candidate_id,
                "expression": req.expression,
                "settings": req.settings,
                "worker_idx": worker_idx,
            },
            metadata={
                "operation_key": req.operation_key,
                "candidate_id": req.candidate_id,
                "worker_idx": worker_idx,
            },
            trace_context=self.owner.active_trace_ctx,
        ) as self.span_obs:
            self.timeout_budget = (
                getattr(
                    self.adapter.settings,
                    "wqb_simulation_poll_timeout_seconds",
                    300.0,
                )
                or 300.0
            )
            self.worker_deadline = time.monotonic() + self.timeout_budget
            for attempt in range(self.max_rate_retries + 1):
                result = self._attempt(attempt)
                if result is not None:
                    return self._record_span_result(result)
            return self._record_span_result(
                self._result(
                    ExternalOperationStatus.FAILED,
                    ExecutionMode.REAL,
                    "SIMULATION_FAILED: retries exhausted",
                )
            )

    def _result(
        self,
        status: ExternalOperationStatus,
        mode: ExecutionMode,
        error_code: str,
        evidence_refs: list[str] | None = None,
    ) -> SimulationResult:
        """Build a non-success result for the current request."""
        extra: dict[str, Any] = {}
        if evidence_refs is not None:
            extra["evidence_refs"] = evidence_refs
        return SimulationResult(
            operation_key=self.req.operation_key,
            candidate_id=self.req.candidate_id,
            status=status,
            execution_mode=mode,
            expression=self.req.expression,
            settings=self.req.settings,
            error_code=error_code,
            observed_at=datetime.now(timezone.utc),
            **extra,
        )

    def _timeout_result(self) -> SimulationResult:
        """Result recorded when the budget or the browser operation timed out."""
        return self._result(
            ExternalOperationStatus.UNKNOWN_EXTERNAL_RESULT,
            ExecutionMode.UNKNOWN_EXTERNAL_RESULT,
            "BROWSER_TIMEOUT",
            [f"error://timeout/{self.req.operation_key}"],
        )

    def _record_span_result(self, result_obj: SimulationResult) -> SimulationResult:
        """Attach the result summary to the trace span and pass the result through."""
        if self.span_obs is None or not hasattr(self.span_obs, "update"):
            return result_obj
        try:
            sim_meta: dict[str, Any] = {}
            if result_obj.alpha_id:
                sim_meta["alpha_id"] = result_obj.alpha_id
                sim_meta["platform_url"] = (
                    f"https://platform.worldquantbrain.com/alphas/{result_obj.alpha_id}"
                )
            self.span_obs.update(
                output={
                    "status": result_obj.status.value
                    if hasattr(result_obj.status, "value")
                    else str(result_obj.status),
                    "alpha_id": result_obj.alpha_id,
                    "metrics": result_obj.metrics,
                    "error_code": result_obj.error_code,
                    "checks": result_obj.checks or [],
                },
                metadata=sim_meta or None,
            )
        except Exception:
            logger.debug("Suppressed exception in _record_span_result()", exc_info=True)
        return result_obj

    def _attempt(self, attempt: int) -> SimulationResult | None:
        """Run one simulation attempt; None means the rate-limit wait elapsed, retry."""
        if time.monotonic() >= self.worker_deadline:
            logger.warning(
                "Simulation total timeout budget (%.0fs) exceeded for candidate %s",
                self.timeout_budget,
                self.req.candidate_id,
            )
            return self._timeout_result()

        self.owner.rate_limiter.wait_if_paused()
        self.adapter.emergency_stop.assert_clear()
        self.adapter.pause_control.assert_clear()

        try:
            result = self.adapter.simulate(self.req)
            self.owner.rate_limiter.reset()
            return result
        except QuotaExceededError as exc:
            return self._handle_quota_error(exc, attempt)
        except BrowserOperationTimeoutError as exc:
            logger.warning(
                "Simulation timed out for candidate %s: %s", self.req.candidate_id, exc
            )
            return self._timeout_result()
        except BrowserContractError as exc:
            if self.adapter._is_run_lease_loss(exc):
                raise
            logger.warning(
                "Browser contract error for candidate %s: %s",
                self.req.candidate_id,
                exc,
            )
            return self._result(
                ExternalOperationStatus.FAILED,
                ExecutionMode.REAL,
                f"SIMULATION_FAILED: {exc}",
                [f"error://contract/{self.req.operation_key}"],
            )
        except Exception as exc:
            if isinstance(
                exc,
                (
                    BrowserAuthenticationRequiredError,
                    EmergencyStopError,
                    RunPausedError,
                ),
            ):
                raise
            logger.error(
                "Unexpected error simulating %s: %s", self.req.candidate_id, exc
            )
            return self._result(
                ExternalOperationStatus.FAILED,
                ExecutionMode.REAL,
                f"SIMULATION_FAILED: {exc}",
            )

    def _handle_quota_error(
        self, exc: QuotaExceededError, attempt: int
    ) -> SimulationResult | None:
        """Pause the pool and retry on HTTP 429; any other quota error is re-raised."""
        message = str(exc).lower()
        if "rate limit" not in message and "429" not in message:
            # Daily quota exhausted, cannot retry
            raise exc
        if attempt >= self.max_rate_retries:
            logger.error(
                "Rate limit (429) retries exhausted for %s after %d attempts: %s",
                self.req.candidate_id,
                self.max_rate_retries,
                exc,
            )
            return self._result(
                ExternalOperationStatus.FAILED,
                ExecutionMode.REAL,
                f"RATE_LIMITED: {exc}",
            )
        wait_time = self.owner.rate_limiter.trigger_rate_limit()
        if time.monotonic() + wait_time >= self.worker_deadline:
            logger.warning(
                "Simulation deadline will expire during 429 wait (%.1fs) for %s",
                wait_time,
                self.req.candidate_id,
            )
            return self._timeout_result()
        logger.warning(
            "Worker hit rate limit (429) on %s. Pausing pool for %.1fs (retry attempt %d/%d)...",
            self.req.candidate_id,
            wait_time,
            attempt + 1,
            self.max_rate_retries,
        )
        time.sleep(wait_time)
        return None


class _BatchSimulation:
    """Method-object form of `BrainDirectApiAdapter.simulate_batch`: locals become attributes, phases become methods."""

    def __init__(self, owner: "BrainDirectApiAdapter") -> None:
        self.owner = owner

    def _worker_simulate(
        self, req: SimulationRequest, worker_idx: int = 0
    ) -> SimulationResult:
        return _SimulationWorker(self).run(req=req, worker_idx=worker_idx)

    def _normalize_requests(self) -> None:
        """Normalize candidates and requests into simulation requests."""
        self.requests: list[SimulationRequest] = []
        for self.item in self.requests_or_candidates:
            if isinstance(self.item, SimulationRequest):
                self.requests.append(self.item)
            elif isinstance(self.item, AlphaCandidate):
                self.sim_settings = (
                    self.settings
                    or getattr(self.owner.settings, "simulation_settings", None)
                    or dict(DEFAULT_SIMULATION_SETTINGS)
                )
                req = SimulationRequest(
                    operation_key=f"sim-batch-{self.item.candidate_id}",
                    candidate_id=self.item.candidate_id,
                    expression=self.item.expression,
                    settings=self.sim_settings,
                )
                self.requests.append(req)
            else:
                self.requests.append(self.item)

    def _reuse_cached_results(self) -> None:
        """Reuse successful cached results by AST fingerprint; queue the rest."""
        self.results: list[SimulationResult | None] = [None] * len(self.requests)
        self.requests_to_execute: list[tuple[int, SimulationRequest]] = []

        # Capture trace context for worker threads and cache spans to inherit parent span
        self.active_trace_ctx = get_active_trace_context()

        # 2. Check SimulationCache BEFORE claiming concurrency slots (Idempotency)
        for idx, req in enumerate(self.requests):
            self.ast_fp = compute_ast_fingerprint(req.expression)
            self.set_hash = compute_settings_hash(
                req.settings, app_settings=self.owner.settings
            )
            self.cached_res: SimulationResult | None = None
            if self.ast_fp:
                self.cached_res = self.owner.simulation_cache.get(
                    self.ast_fp, self.set_hash, max_age_days=30.0
                )
            if (
                self.cached_res is not None
                and self.cached_res.status == ExternalOperationStatus.SUCCEEDED
            ):
                logger.info(
                    "Simulation cache hit for AST fingerprint %s (candidate %s)",
                    self.ast_fp[:12],
                    req.candidate_id,
                )
                self.evidence = [
                    f"cache://ast_fingerprint/{self.ast_fp}",
                    *self.cached_res.evidence_refs,
                ]
                self.reused_res = self.cached_res.model_copy(
                    update={
                        "operation_key": req.operation_key,
                        "candidate_id": req.candidate_id,
                        "expression": req.expression or self.cached_res.expression,
                        "settings": req.settings or self.cached_res.settings,
                        "evidence_refs": self.evidence,
                        "observed_at": datetime.now(timezone.utc),
                    }
                )
                if self.owner.simulation_store is not None:
                    self.owner.simulation_store.complete_simulation(self.reused_res)

                with LangfuseTracer.trace_span(
                    name=f"simulate_alpha:{req.candidate_id}",
                    input_data={
                        "candidate_id": req.candidate_id,
                        "expression": req.expression,
                        "settings": req.settings,
                        "worker_idx": idx,
                        "cached": True,
                    },
                    metadata={
                        "operation_key": req.operation_key,
                        "candidate_id": req.candidate_id,
                        "worker_idx": idx,
                        "cached": True,
                        "ast_fingerprint": self.ast_fp,
                    },
                    trace_context=self.active_trace_ctx,
                ) as self.cache_span_obs:
                    if self.cache_span_obs is not None and hasattr(
                        self.cache_span_obs, "update"
                    ):
                        try:
                            self.cache_meta: dict[str, Any] = {}
                            if self.reused_res.alpha_id:
                                self.cache_meta["alpha_id"] = self.reused_res.alpha_id
                                self.cache_meta["platform_url"] = (
                                    f"https://platform.worldquantbrain.com/alphas/{self.reused_res.alpha_id}"
                                )
                            self.cache_span_obs.update(
                                output={
                                    "status": (
                                        self.reused_res.status.value
                                        if hasattr(self.reused_res.status, "value")
                                        else str(self.reused_res.status)
                                    ),
                                    "alpha_id": self.reused_res.alpha_id,
                                    "metrics": self.reused_res.metrics,
                                    "error_code": self.reused_res.error_code,
                                    "checks": self.reused_res.checks or [],
                                    "cache_hit": True,
                                },
                                metadata=self.cache_meta or None,
                            )
                        except Exception:
                            logger.debug(
                                "Suppressed exception in simulate_batch()",
                                exc_info=True,
                            )
                            pass

                self.results[idx] = self.reused_res
            else:
                self.requests_to_execute.append((idx, req))

    def _configure_pool(self) -> None:
        """Size the worker pool and its rate limiter from settings."""
        self.concurrency = self.owner._worker_pool_concurrency(
            self.max_concurrency, self.max_workers
        )
        self.concurrency = max(1, min(self.concurrency, len(self.requests_to_execute)))

        # 4. Worker simulation with error isolation, staggered initiation, and 429 backoff
        self.poll_interval = self.owner.settings.wqb_simulation_poll_interval_seconds
        self.initial_backoff = (
            0.05
            if (
                "PYTEST_CURRENT_TEST" in os.environ
                or (self.poll_interval is not None and self.poll_interval < 0.1)
            )
            else 30.0
        )
        self.rate_limiter = _PoolRateLimiter(initial_backoff=self.initial_backoff)

        # Stagger delay base (e.g. 1.5s * worker_idx to prevent hitting WorldQuant API at the same millisecond)
        self.stagger_step = getattr(
            self.owner.settings, "wqb_simulation_stagger_delay_seconds", 1.5
        )
        if self.poll_interval is not None and self.poll_interval < 0.1:
            self.stagger_step = min(self.stagger_step, self.poll_interval)

    def _dispatch_workers(self) -> None:
        """Simulate queued requests sequentially or on a thread pool."""
        if len(self.requests_to_execute) == 1 or self.concurrency == 1:
            for submit_idx, (idx, req) in enumerate(self.requests_to_execute):
                self.results[idx] = self._worker_simulate(req, worker_idx=submit_idx)
        else:
            self.first_session_exception: Exception | None = None
            with ThreadPoolExecutor(max_workers=self.concurrency) as self.executor:
                self.parent_context = copy_context()
                self.future_to_idx = {
                    self.executor.submit(
                        self.parent_context.copy().run,
                        self._worker_simulate,
                        req,
                        submit_idx,
                    ): idx
                    for submit_idx, (idx, req) in enumerate(self.requests_to_execute)
                }
                for self.future in as_completed(self.future_to_idx):
                    idx = self.future_to_idx[self.future]
                    try:
                        self.results[idx] = self.future.result()
                    except (
                        BrowserAuthenticationRequiredError,
                        EmergencyStopError,
                        RunPausedError,
                        QuotaExceededError,
                    ) as exc:
                        if self.first_session_exception is None:
                            self.first_session_exception = exc
            if self.first_session_exception is not None:
                raise self.first_session_exception

    def run(
        self,
        requests_or_candidates: Sequence[SimulationRequest | AlphaCandidate],
        settings: dict[str, Any] | None = None,
        max_concurrency: int | None = None,
        *,
        max_workers: int | None = None,
    ) -> list[SimulationResult]:
        self.requests_or_candidates = requests_or_candidates
        self.settings = settings
        self.max_concurrency = max_concurrency
        self.max_workers = max_workers
        if not self.requests_or_candidates:
            return []

        # 1. Normalize input items into SimulationRequest objects
        self._normalize_requests()

        self._reuse_cached_results()

        # If all candidates had cache hits, return immediately without network calls
        if not self.requests_to_execute:
            return [r for r in self.results if r is not None]

        # 3. Determine concurrency
        self._configure_pool()

        self._dispatch_workers()

        return [r for r in self.results if r is not None]


class _SimulationRun:
    """Method-object form of `BrainDirectApiAdapter.simulate`: locals become attributes, phases become methods."""

    def __init__(self, owner: "BrainDirectApiAdapter") -> None:
        self.owner = owner

    def run(self, request: SimulationRequest) -> SimulationResult:
        self.request = request
        early = self._resume_existing()
        if early is not None:
            return early

        # Check AST fingerprint cache before reserving quota or calling API
        early = self._reuse_cached()
        if early is not None:
            return early

        early = self._reserve_operation()
        if early is not None:
            return early

        self.client_ctx = self.owner._client()
        self.sim_id: str | None = None
        self.timeout = (
            getattr(self.owner.settings, "wqb_simulation_poll_timeout_seconds", 300.0)
            or 300.0
        )
        self.post_timeout = min(180.0, self.timeout)
        self.post_deadline = time.monotonic() + self.post_timeout
        try:
            self._submit_simulation()

            return self._poll_simulation()

        except BrowserOperationTimeoutError:
            self.unknown_res = SimulationResult(
                operation_key=self.request.operation_key,
                candidate_id=self.request.candidate_id,
                status=ExternalOperationStatus.UNKNOWN_EXTERNAL_RESULT,
                execution_mode=ExecutionMode.UNKNOWN_EXTERNAL_RESULT,
                external_id=self.sim_id,
                expression=self.request.expression,
                settings=self.request.settings,
                error_code="SIMULATION_TIMEOUT",
                evidence_refs=self.owner._evidence(
                    {
                        "operation": "simulate",
                        "request_key": self.request.operation_key,
                        "simulation_id": self.sim_id,
                        "reason": "external poll deadline exceeded",
                    }
                ),
                observed_at=datetime.now(timezone.utc),
            )
            if self.owner.simulation_store is not None:
                self.owner.simulation_store.complete_simulation(self.unknown_res)
            raise
        except BrowserAuthenticationRequiredError:
            raise
        except BrowserContractError as exc:
            if self.owner._is_run_lease_loss(exc):
                raise
            self.failed_res = SimulationResult(
                operation_key=self.request.operation_key,
                candidate_id=self.request.candidate_id,
                status=ExternalOperationStatus.FAILED,
                execution_mode=ExecutionMode.REAL,
                external_id=self.sim_id,
                expression=self.request.expression,
                settings=self.request.settings,
                error_code=f"SIMULATION_FAILED: {exc}",
                evidence_refs=self.owner._evidence(
                    {
                        "operation": "simulate",
                        "request_key": self.request.operation_key,
                        "simulation_id": self.sim_id,
                        "reason": str(exc),
                    }
                ),
                observed_at=datetime.now(timezone.utc),
            )
            if self.owner.simulation_store is not None:
                self.owner.simulation_store.complete_simulation(self.failed_res)
            return self.failed_res
        finally:
            if self.owner._http_client is None:
                self.client_ctx.close()

    def _resume_existing(self) -> SimulationResult | None:
        """Return a stored simulation for this operation key when one exists."""
        if self.owner.simulation_store is not None:
            self.existing = self.owner.simulation_store.get_simulation(
                self.request.operation_key
            )
            if self.existing is not None:
                if self.existing.candidate_id != self.request.candidate_id:
                    raise BrowserContractError(
                        "simulation operation key belongs to another candidate"
                    )
                if self.existing.status in {
                    ExternalOperationStatus.SUCCEEDED,
                    "SUCCEEDED",
                }:
                    if self.existing.alpha_id and (
                        self.existing.metrics_source != "worldquant_api"
                        or not {"train", "test"}.issubset(self.existing.metric_sets)
                    ):
                        self.reconciled = self.owner._reconcile_existing_simulation(
                            self.existing, settings=self.request.settings
                        )
                        if self.reconciled is not None:
                            self.owner.simulation_store.complete_simulation(
                                self.reconciled
                            )
                            return self.reconciled
                    if not self.existing.settings:
                        self.updated = self.existing.model_copy(
                            update={"settings": self.request.settings}
                        )
                        self.owner.simulation_store.complete_simulation(self.updated)
                        return self.updated
                    return self.existing
                if self.existing.status in {ExternalOperationStatus.FAILED, "FAILED"}:
                    return self.existing
                if self.existing.status in {ExternalOperationStatus.PENDING, "PENDING"}:
                    pass
                else:
                    self.updated_existing = self.existing.model_copy(
                        update={
                            "status": ExternalOperationStatus.UNKNOWN_EXTERNAL_RESULT,
                            "execution_mode": ExecutionMode.UNKNOWN_EXTERNAL_RESULT,
                            "settings": self.request.settings,
                            "error_code": "SIMULATION_RESERVATION_REQUIRES_RECONCILIATION",
                        }
                    )
                    self.owner.simulation_store.complete_simulation(
                        self.updated_existing
                    )
                    return self.updated_existing
        return None

    def _reuse_cached(self) -> SimulationResult | None:
        """Reuse a cached successful simulation by AST fingerprint."""
        self.ast_fp = compute_ast_fingerprint(self.request.expression)
        self.set_hash = compute_settings_hash(
            self.request.settings, app_settings=self.owner.settings
        )

        if self.ast_fp:
            self.cached_res = self.owner.simulation_cache.get(
                self.ast_fp, self.set_hash, max_age_days=30.0
            )
            if (
                self.cached_res is not None
                and self.cached_res.status == ExternalOperationStatus.SUCCEEDED
            ):
                logger.info(
                    "Simulation cache hit for AST fingerprint %s (candidate %s)",
                    self.ast_fp[:12],
                    self.request.candidate_id,
                )
                self.evidence = [
                    f"cache://ast_fingerprint/{self.ast_fp}",
                    *self.cached_res.evidence_refs,
                ]
                self.reused_res = self.cached_res.model_copy(
                    update={
                        "operation_key": self.request.operation_key,
                        "candidate_id": self.request.candidate_id,
                        "expression": self.request.expression
                        or self.cached_res.expression,
                        "settings": self.request.settings or self.cached_res.settings,
                        "evidence_refs": self.evidence,
                        "observed_at": datetime.now(timezone.utc),
                    }
                )
                if self.owner.simulation_store is not None:
                    self.owner.simulation_store.complete_simulation(self.reused_res)
                return self.reused_res
        return None

    def _reserve_operation(self) -> SimulationResult | None:
        """Reserve the operation; return the stored result on a duplicate."""
        self.owner._before_external(
            "simulation", self.owner.settings.wqb_daily_simulation_limit
        )
        self.reservation_created = False
        if self.owner.simulation_store is not None:
            self.reserved, self.reservation_created = (
                self.owner.simulation_store.reserve_simulation(
                    operation_key=self.request.operation_key,
                    candidate_id=self.request.candidate_id,
                    settings=self.request.settings,
                )
            )
            if not self.reservation_created:
                if self.reserved.candidate_id != self.request.candidate_id:
                    raise BrowserContractError(
                        "simulation operation key belongs to another candidate"
                    )
                if self.reserved.status in {
                    ExternalOperationStatus.SUCCEEDED,
                    "SUCCEEDED",
                }:
                    return self.reserved
                if self.reserved.status in {ExternalOperationStatus.FAILED, "FAILED"}:
                    return self.reserved
                if self.reserved.status in {ExternalOperationStatus.PENDING, "PENDING"}:
                    pass
                else:
                    self.updated_reserved = self.reserved.model_copy(
                        update={
                            "status": ExternalOperationStatus.UNKNOWN_EXTERNAL_RESULT,
                            "execution_mode": ExecutionMode.UNKNOWN_EXTERNAL_RESULT,
                            "error_code": "SIMULATION_RESERVATION_REQUIRES_RECONCILIATION",
                        }
                    )
                    self.owner.simulation_store.complete_simulation(
                        self.updated_reserved
                    )
                    return self.updated_reserved
        return None

    def _submit_simulation(self) -> None:
        """POST the simulation and resolve its id and polling cadence."""
        self.normalized_settings = _normalize_settings(
            self.request.settings, app_settings=self.owner.settings
        )
        self.payload = {
            "type": "REGULAR",
            "settings": self.normalized_settings,
            "regular": self.request.expression,
        }
        self.resp = self.owner._api_post(
            self.client_ctx,
            "/simulations",
            self.payload,
            deadline=self.post_deadline,
            operation_key=self.request.operation_key,
        )
        if "Location" in self.resp.headers:
            self.loc = self.resp.headers["Location"].rstrip("/").split("/")[-1]
            if self.loc:
                self.sim_id = self.loc

        if not self.sim_id:
            try:
                self.resp_json = self.resp.json()
                if isinstance(self.resp_json, dict):
                    self.sim_id = self.resp_json.get("id") or self.resp_json.get(
                        "simulation_id"
                    )
            except Exception:
                logger.debug("Suppressed exception in simulate()", exc_info=True)
                pass

        if not self.sim_id:
            raise BrowserContractError(
                "Simulation submission succeeded but no simulation ID was returned"
            )

        # Reset poll deadline so queue/submit wait does not consume simulation computation timeout
        self.deadline = time.monotonic() + self.timeout

        # Exponential Backoff Async Polling Loop
        self.poll_interval = self.owner.settings.wqb_simulation_poll_interval_seconds
        if self.poll_interval <= 0:
            self.poll_interval = 1.0
        self.current_interval = min(1.0, self.poll_interval)
        self.backoff_factor = 1.5
        self.max_interval = 5.0

    def _complete_simulation(self) -> SimulationResult | None:
        """Fetch alpha details and persist a succeeded simulation."""
        if (
            self.status in {"COMPLETE", "COMPLETED", "FINISHED", "SUCCESS", "SUCCEEDED"}
            or self.alpha_id is not None
        ):
            self.metrics: dict[str, float] = {}
            self.metric_sets: dict[str, dict[str, float]] = {}
            self.quality_grade: str | None = None
            self.checks: list[dict[str, Any]] = []
            self.train_dataset_id: str | None = None
            self.test_dataset_id: str | None = None

            if self.alpha_id:
                self.details = self.owner._fetch_alpha_details(
                    self.client_ctx,
                    self.alpha_id,
                    deadline=self.deadline,
                    operation_key=self.request.operation_key,
                )
                if self.details is not None:
                    self.metrics = self.details.get("metrics", {})
                    self.metric_sets = self.details.get("metric_sets", {})
                    self.quality_grade = self.details.get("quality_grade")
                    self.checks = self.details.get("checks", [])
                    self.train_dataset_id = _optional_text(
                        self.details.get("train_dataset_id")
                        or self.details.get("trainDatasetId")
                    )
                    self.test_dataset_id = _optional_text(
                        self.details.get("test_dataset_id")
                        or self.details.get("testDatasetId")
                    )

            if not self.train_dataset_id and (self.alpha_id or self.sim_id):
                self.train_dataset_id = f"wqb-is-{self.alpha_id or self.sim_id}"
            if not self.test_dataset_id and (self.alpha_id or self.sim_id):
                self.test_dataset_id = f"wqb-os-{self.alpha_id or self.sim_id}"

            if not self.metrics:
                self.metrics = _finite_metrics(
                    self.poll_data.get("metrics") or self.poll_data.get("is")
                )
                self.metric_sets = _metric_sets(
                    self.poll_data.get("metric_sets") or self.poll_data
                )

            self.evidence = self.owner._evidence(
                {
                    "operation": "simulate",
                    "request_key": self.request.operation_key,
                    "simulation_id": self.sim_id,
                    "alpha_id": self.alpha_id,
                    "response": self.poll_data,
                }
            )

            self.simulation_res = SimulationResult(
                operation_key=self.request.operation_key,
                candidate_id=self.request.candidate_id,
                status=ExternalOperationStatus.SUCCEEDED,
                execution_mode=ExecutionMode.REAL,
                external_id=self.sim_id or self.alpha_id,
                alpha_id=self.alpha_id,
                expression=self.request.expression,
                settings=self.request.settings,
                metrics=self.metrics,
                metric_sets=self.metric_sets,
                metrics_source="worldquant_api",
                provenance=EvidenceProvenance.AUTHORITATIVE,
                fitness_mode=FitnessMode.EMPIRICAL,
                train_dataset_id=self.train_dataset_id,
                test_dataset_id=self.test_dataset_id,
                quality_grade=self.quality_grade,
                checks=self.checks,
                evidence_refs=self.evidence,
                observed_at=datetime.now(timezone.utc),
            )
            if self.owner.simulation_store is not None:
                self.owner.simulation_store.complete_simulation(self.simulation_res)

            if self.ast_fp:
                self.owner.simulation_cache.put(
                    self.ast_fp, self.set_hash, self.simulation_res
                )

            return self.simulation_res
        return None

    def _fail_simulation(self) -> SimulationResult | None:
        """Persist a failed simulation reported by the platform."""
        if self.status in {"ERROR", "FAILED", "CANCELLED"}:
            self.reason = (
                self.poll_data.get("message")
                or self.poll_data.get("error")
                or self.status
            )
            self.evidence = self.owner._evidence(
                {
                    "operation": "simulate",
                    "request_key": self.request.operation_key,
                    "simulation_id": self.sim_id,
                    "status": self.status,
                    "reason": str(self.reason),
                }
            )
            self.failed_res = SimulationResult(
                operation_key=self.request.operation_key,
                candidate_id=self.request.candidate_id,
                status=ExternalOperationStatus.FAILED,
                execution_mode=ExecutionMode.REAL,
                external_id=self.sim_id,
                expression=self.request.expression,
                settings=self.request.settings,
                error_code=f"SIMULATION_{self.status}: {self.reason}",
                evidence_refs=self.evidence,
                observed_at=datetime.now(timezone.utc),
            )
            if self.owner.simulation_store is not None:
                self.owner.simulation_store.complete_simulation(self.failed_res)
            return self.failed_res
        return None

    def _poll_simulation(self) -> SimulationResult:
        """Poll the simulation until it completes, fails or times out."""
        while True:
            if time.monotonic() >= self.deadline:
                raise BrowserOperationTimeoutError(self.request.operation_key)

            self.owner.emergency_stop.assert_clear()
            self.owner.pause_control.assert_clear()
            if self.owner.lease_renewer is not None:
                self.owner.lease_renewer()

            self.poll_data = self.owner._api_get(
                self.client_ctx,
                f"/simulations/{self.sim_id}",
                deadline=self.deadline,
                operation_key=self.request.operation_key,
            )
            if not isinstance(self.poll_data, dict):
                self.owner._sleep_with_deadline(
                    self.current_interval,
                    deadline=self.deadline,
                    operation_key=self.request.operation_key,
                )
                self.current_interval = min(
                    self.max_interval, self.current_interval * self.backoff_factor
                )
                continue

            self.status = str(self.poll_data.get("status", "")).upper()
            self.alpha_id = _optional_text(
                self.poll_data.get("alpha")
                or self.poll_data.get("alpha_id")
                or self.poll_data.get("alphaId")
            )

            early = self._complete_simulation()
            if early is not None:
                return early

            early = self._fail_simulation()
            if early is not None:
                return early

            self.owner._sleep_with_deadline(
                self.current_interval,
                deadline=self.deadline,
                operation_key=self.request.operation_key,
            )
            self.current_interval = min(
                self.max_interval, self.current_interval * self.backoff_factor
            )


class _SubmitRun:
    """Method-object form of `BrainDirectApiAdapter._submit`: locals become attributes, phases become methods."""

    def __init__(self, owner: "BrainDirectApiAdapter") -> None:
        self.owner = owner

    def run(self, request: SubmissionRequest) -> SubmissionRecord:
        self.request = request
        if not request.alpha_id:
            raise BrowserContractError("submission requires a reconciled alpha id")
        self.alpha_id: str = request.alpha_id
        self.owner._before_external(
            "submission", self.owner.settings.wqb_daily_submission_limit
        )

        self.client_ctx = self.owner._client()
        try:
            # Step 0: Pre-check submission checks via GET /alphas/{alpha_id}/check
            self._run_precheck()

            early = self._reject_on_failed_checks()
            if early is not None:
                return early

            self._post_submit_step_one()
            self._resolve_submit_outcome()

            self._build_submission_record()

            return self.record
        finally:
            if self.owner._http_client is None:
                self.client_ctx.close()

    def _run_precheck(self) -> None:
        """Run the platform pre-submission checks and classify them."""
        if getattr(self.owner.settings, "wqb_check_submission_before_submit", True):
            self.check_data = self.owner.check_submission(
                self.alpha_id,
                client=self.client_ctx,
                poll_pending=True,
                timeout=getattr(self.owner, "submit_delay_seconds", 30.0),
            )
        else:
            self.check_data = {}

        self.is_checks = (self.check_data.get("is", {}) or {}).get("checks", [])
        if not isinstance(self.is_checks, list):
            self.is_checks = self.check_data.get("checks", [])
        if not isinstance(self.is_checks, list):
            self.is_checks = []

        self.failed_checks = [
            c
            for c in self.is_checks
            if isinstance(c, dict)
            and (
                c.get("result") in ("FAIL", "FAILED")
                or c.get("status") in ("FAIL", "FAILED")
            )
        ]
        self.pending_checks = [
            c
            for c in self.is_checks
            if isinstance(c, dict)
            and (c.get("result") == "PENDING" or c.get("status") == "PENDING")
        ]

    def _log_precheck_failure(self) -> None:
        """Log the failed or pending checks and parse correlation feedback."""
        self.failed_names = [c.get("name", "UNKNOWN") for c in self.failed_checks]
        self.pending_names = [c.get("name", "UNKNOWN") for c in self.pending_checks]
        logger.warning(
            "Submission pre-check failed for alpha %s: failed=%s, pending=%s. Aborting submit request to prevent 403.",
            self.alpha_id,
            self.failed_names,
            self.pending_names,
        )

        # Ingest correlation feedback if self-correlation or similar check failed
        if hasattr(self.check_data, "get"):
            try:
                self.feedback = CorrelationFeedbackParser.parse_submit_response(
                    alpha_id=self.alpha_id,
                    status_code=200,
                    response_json=self.check_data,
                    expression=self.request.expression or "",
                    candidate_id=self.request.candidate_id,
                )
                if self.feedback:
                    self.owner._ingest_correlation_feedback(self.feedback, self.request)
            except Exception as fb_exc:
                logger.debug("Failed parsing pre-check feedback: %s", fb_exc)

    def _reconcile_alpha_for_precheck(self) -> None:
        """Reconcile the alpha status and metrics for the rejection record."""
        self.reconciled_details = self.owner._fetch_alpha_details(
            self.client_ctx, self.alpha_id
        )
        self.date_submitted = (self.reconciled_details or {}).get("dateSubmitted")
        self.alpha_status = (self.reconciled_details or {}).get("status")
        self.alpha_stage = (self.reconciled_details or {}).get("stage", "IS")

        self.check_reasons = [f"CHECK_FAIL:{name}" for name in self.failed_names]
        if self.pending_names:
            self.check_reasons.extend(
                [f"CHECK_PENDING:{name}" for name in self.pending_names]
            )

        self.evidence = self.owner._evidence(
            {
                "operation": "submit_precheck",
                "request_key": self.request.operation_key,
                "alpha_id": self.alpha_id,
                "check_status": "FAILED",
                "failed_checks": self.failed_names,
                "pending_checks": self.pending_names,
                "date_submitted": self.date_submitted,
                "alpha_status": self.alpha_status,
                "alpha_stage": self.alpha_stage,
            }
        )
        self.evidence.extend(self.check_reasons)

        self.is_metrics = (
            (self.reconciled_details or {}).get("metrics")
            or (self.reconciled_details or {}).get("is")
            or {}
        )
        self.sharpe_val = self.is_metrics.get("sharpe")
        self.fitness_val = self.is_metrics.get("fitness")
        self.turnover_val = self.is_metrics.get("turnover")
        self.returns_val = self.is_metrics.get("returns")

    def _persist_rejection(self) -> None:
        """Build and persist the rejected submission record."""
        self.record = SubmissionRecord(
            operation_key=self.request.operation_key,
            candidate_id=self.request.candidate_id,
            candidate_fingerprint=self.request.candidate_fingerprint,
            request_hash=request_hash(self.request),
            status=SubmissionStatus.FAILED,
            external_id=self.alpha_id,
            evidence_refs=self.evidence,
            alpha_id=self.alpha_id,
            stage=self.alpha_stage or "IS",
            date_submitted=self.date_submitted,
            sharpe=float(self.sharpe_val) if self.sharpe_val is not None else None,
            fitness=float(self.fitness_val) if self.fitness_val is not None else None,
            turnover=float(self.turnover_val)
            if self.turnover_val is not None
            else None,
            returns=float(self.returns_val) if self.returns_val is not None else None,
            expression=self.request.expression,
        )
        if self.owner.submission_store is not None:
            try:
                self.owner.submission_store.update(
                    self.request.operation_key,
                    status=self.record.status,
                    external_id=self.record.external_id,
                    evidence_refs=self.record.evidence_refs,
                    alpha_id=self.record.alpha_id,
                    stage=self.record.stage,
                    date_submitted=self.record.date_submitted,
                    sharpe=self.record.sharpe,
                    fitness=self.record.fitness,
                    turnover=self.record.turnover,
                    returns=self.record.returns,
                )
            except Exception as store_exc:
                logger.warning("Failed updating submission store: %s", store_exc)

    def _reject_on_failed_checks(self) -> SubmissionRecord | None:
        """Persist a rejected submission when pre-checks fail or are pending."""
        if self.failed_checks or self.pending_checks:
            self._log_precheck_failure()

            self._reconcile_alpha_for_precheck()

            self._persist_rejection()
            return self.record
        return None

    def _post_submit_step_one(self) -> None:
        """POST the first submit step, re-authenticating once if needed."""
        if self.is_checks:
            logger.info(
                "Alpha %s passed all %d platform submission checks. Proceeding to submit...",
                self.alpha_id,
                len(self.is_checks),
            )

        # Step 1: Initial submit request POST /alphas/{alpha_id}/submit
        try:
            self.resp1 = self.owner._api_post(
                self.client_ctx, f"/alphas/{self.alpha_id}/submit", {}
            )
        except BrowserAuthenticationRequiredError:
            if (
                self.owner.settings.wqb_email
                and self.owner.settings.wqb_password
                and self.owner.settings.wqb_email.get_secret_value().strip()
                and self.owner.settings.wqb_password.get_secret_value().strip()
            ):
                self.owner.auth_session.get_cookie_header(
                    force_refresh=True, client=self.client_ctx
                )
                self.resp1 = self.owner._api_post(
                    self.client_ctx, f"/alphas/{self.alpha_id}/submit", {}
                )
            else:
                raise

    def _handle_step_one_rejection(self) -> None:
        """Reconcile a submit that the platform rejected at step one."""
        logger.warning(
            "Step 1 submit rejected with HTTP %s for alpha %s",
            self.resp1.status_code,
            self.alpha_id,
        )
        if hasattr(self.resp1, "text") and (
            "selfCorrelated" in self.resp1.text or self.resp1.status_code == 403
        ):
            try:
                self.resp1_json = (
                    self.resp1.json()
                    if callable(getattr(self.resp1, "json", None))
                    else {}
                )
                if isinstance(self.resp1_json, dict):
                    self.feedback = CorrelationFeedbackParser.parse_submit_response(
                        alpha_id=self.alpha_id,
                        status_code=self.resp1.status_code,
                        response_json=self.resp1_json,
                        expression=self.request.expression or "",
                        candidate_id=self.request.candidate_id,
                    )
                    self.owner._ingest_correlation_feedback(self.feedback, self.request)
            except Exception:
                logger.debug("Suppressed exception in _submit()", exc_info=True)
                pass
        self.resp = self.resp1
        self.reconciled_details = self.owner._fetch_alpha_details(
            self.client_ctx, self.alpha_id
        )
        self.date_submitted = (self.reconciled_details or {}).get("dateSubmitted")
        self.alpha_status = (self.reconciled_details or {}).get("status")
        self.alpha_stage = (self.reconciled_details or {}).get("stage")
        self.is_truly_submitted = False
        self.status = SubmissionStatus.FAILED

    def _confirm_second_step(self) -> None:
        """Wait, POST the confirmation step and reconcile the alpha status."""
        logger.info(
            "Step 1 submit returned HTTP %s (queued correlation check) for alpha %s. Waiting %ss for Step 2 OS transfer confirmation...",
            self.resp1.status_code,
            self.alpha_id,
            getattr(self.owner, "submit_delay_seconds", 30.0),
        )

        # Server computes SELF_CORRELATION (wait 30s)
        self.delay = getattr(self.owner, "submit_delay_seconds", 30.0)
        if self.delay > 0:
            time.sleep(self.delay)

        # Re-open / refresh auth client context before POST step 2 if not using static http_client
        if self.owner._http_client is None:
            self.client_ctx.close()
            self.client_ctx = self.owner._client()

        # Step 2: Second submit POST to confirm transfer to OS
        try:
            self.resp2 = self.owner._api_post(
                self.client_ctx, f"/alphas/{self.alpha_id}/submit", {}
            )
        except BrowserAuthenticationRequiredError:
            if (
                self.owner.settings.wqb_email
                and self.owner.settings.wqb_password
                and self.owner.settings.wqb_email.get_secret_value().strip()
                and self.owner.settings.wqb_password.get_secret_value().strip()
            ):
                self.owner.auth_session.get_cookie_header(
                    force_refresh=True, client=self.client_ctx
                )
                self.resp2 = self.owner._api_post(
                    self.client_ctx,
                    f"/alphas/{self.alpha_id}/submit",
                    {},
                )
            else:
                raise

        self.resp = self.resp2
        self.is_http_ok = self.resp.status_code in {200, 201, 204}

        # Reconcile state via GET /alphas/{alpha_id}
        self.reconciled_details = self.owner._fetch_alpha_details(
            self.client_ctx, self.alpha_id
        )
        self.date_submitted = (self.reconciled_details or {}).get("dateSubmitted")
        self.alpha_status = (self.reconciled_details or {}).get("status")
        self.alpha_stage = (self.reconciled_details or {}).get("stage")

        self.is_truly_submitted = (
            self.date_submitted is not None
            or self.alpha_status == "ACTIVE"
            or self.alpha_stage == "OS"
        ) and self.alpha_stage != "IS"

        if self.is_truly_submitted:
            self.status = SubmissionStatus.SUCCEEDED
        elif self.resp.status_code in {400, 403, 422} or (
            self.is_http_ok and not self.is_truly_submitted
        ):
            self.status = SubmissionStatus.FAILED
            logger.warning(
                "Step 2 submission rejected for alpha %s: Step 1 returned HTTP %s (queued correlation check), but Step 2 returned HTTP %s (stage=%s, status=%s)",
                self.alpha_id,
                self.resp1.status_code,
                self.resp.status_code,
                self.alpha_stage,
                self.alpha_status,
            )
        else:
            self.status = SubmissionStatus.UNKNOWN_EXTERNAL_RESULT

    def _parse_correlation_feedback(self) -> None:
        """Extract self-correlation feedback from the final response text."""
        if hasattr(self.resp, "text") and (
            "selfCorrelated" in self.resp.text or self.resp.status_code == 403
        ):
            try:
                self.resp_json = (
                    self.resp.json()
                    if callable(getattr(self.resp, "json", None))
                    else {}
                )
                if isinstance(self.resp_json, dict):
                    self.feedback = CorrelationFeedbackParser.parse_submit_response(
                        alpha_id=self.alpha_id,
                        status_code=self.resp.status_code,
                        response_json=self.resp_json,
                        expression=self.request.expression or "",
                        candidate_id=self.request.candidate_id,
                    )
                    self.owner._ingest_correlation_feedback(self.feedback, self.request)
            except Exception:
                logger.debug("Suppressed exception in _submit()", exc_info=True)
                pass

    def _resolve_submit_outcome(self) -> None:
        """Confirm the submit outcome from the response and the alpha details."""
        if self.resp1.status_code in {400, 403, 422}:
            self._handle_step_one_rejection()
        else:
            self._confirm_second_step()

            # Parse self-correlation feedback if present in Step 2 response
            self._parse_correlation_feedback()

    def _build_submission_record(self) -> None:
        """Build and persist the submission record."""
        self.is_metrics = (
            (self.reconciled_details or {}).get("metrics")
            or (self.reconciled_details or {}).get("is")
            or {}
        )
        self.sharpe_val = self.is_metrics.get("sharpe")
        self.fitness_val = self.is_metrics.get("fitness")
        self.turnover_val = self.is_metrics.get("turnover")
        self.returns_val = self.is_metrics.get("returns")

        self.evidence = self.owner._evidence(
            {
                "operation": "submit",
                "request_key": self.request.operation_key,
                "alpha_id": self.alpha_id,
                "status_code": self.resp.status_code,
                "date_submitted": self.date_submitted,
                "alpha_status": self.alpha_status,
                "alpha_stage": self.alpha_stage,
                "body_snippet": self.resp.text[:500]
                if hasattr(self.resp, "text")
                else None,
            }
        )

        self.record = SubmissionRecord(
            operation_key=self.request.operation_key,
            candidate_id=self.request.candidate_id,
            candidate_fingerprint=self.request.candidate_fingerprint,
            request_hash=request_hash(self.request),
            status=self.status,
            external_id=self.alpha_id,
            evidence_refs=self.evidence,
            alpha_id=self.alpha_id,
            stage=self.alpha_stage or ("OS" if self.is_truly_submitted else "IS"),
            date_submitted=self.date_submitted,
            sharpe=float(self.sharpe_val) if self.sharpe_val is not None else None,
            fitness=float(self.fitness_val) if self.fitness_val is not None else None,
            turnover=float(self.turnover_val)
            if self.turnover_val is not None
            else None,
            returns=float(self.returns_val) if self.returns_val is not None else None,
            expression=self.request.expression,
        )

        if self.owner.submission_store is not None:
            try:
                self.owner.submission_store.update(
                    self.request.operation_key,
                    status=self.status,
                    external_id=self.alpha_id,
                    evidence_refs=self.evidence,
                    alpha_id=self.alpha_id,
                    stage=self.record.stage,
                    date_submitted=self.record.date_submitted,
                    sharpe=self.record.sharpe,
                    fitness=self.record.fitness,
                    turnover=self.record.turnover,
                    returns=self.record.returns,
                    expression=self.record.expression,
                )
            except Exception as store_exc:
                logger.warning("Failed to update submission store: %s", store_exc)


class _OsPnlSync:
    """Method-object form of `BrainDirectApiAdapter.sync_os_daily_pnl`: locals become attributes, phases become methods."""

    def __init__(self, owner: "BrainDirectApiAdapter") -> None:
        self.owner = owner
        self.pnl_dict: Any = None

    def run(
        self,
        engine: Any | None = None,
        force_refresh: bool = False,
        max_alphas: int = 100,
    ) -> int:
        self.engine = engine
        self.force_refresh = force_refresh
        self.max_alphas = max_alphas
        self.synced_count = 0
        self.db_engine = self.engine or getattr(
            self.owner.simulation_store, "engine", None
        )
        # ADR-155: DB-First Strategy - Read from local submission_store first to prevent rate-limiting on startup
        self.known_alphas = self.owner.get_known_submitted_alphas(
            fetch_remote=not self.force_refresh
        )
        if self.force_refresh:
            self.fetched = self.owner.fetch_submitted_alphas(
                fail_open_on_rate_limit=True
            )
            if self.fetched:
                self.known_alphas = self.fetched

        self.client_ctx = self.owner._client()
        try:
            for self.alpha_item in self.known_alphas[: self.max_alphas]:
                if self._sync_alpha():
                    break
            return self.synced_count
        finally:
            if self.owner._http_client is None:
                self.client_ctx.close()

    def _skip_synced_alpha(self) -> bool | None:
        """Skip alphas without an id or already stored with PnL history."""
        self.aid = (
            self.alpha_item.get("id")
            if isinstance(self.alpha_item, dict)
            else getattr(self.alpha_item, "alpha_id", None)
            or getattr(self.alpha_item, "id", None)
        )
        if not self.aid:
            return False

        # Check if already cached in DB
        if not self.force_refresh and self.db_engine is not None:
            try:
                with Session(self.db_engine) as self.session:
                    self.existing = self.session.get(
                        KnownOsDailyPnlRecord, str(self.aid)
                    )
                    if self.existing and self.existing.trading_days_count > 0:
                        self.synced_count += 1
                        return False
            except Exception:
                logger.debug(
                    "Suppressed exception in sync_os_daily_pnl()", exc_info=True
                )
                pass
        return None

    def _store_daily_pnl(self) -> None:
        """Persist the downloaded daily PnL series with the alpha's metadata."""
        if self.pnl_dict and self.db_engine is not None:
            try:
                self.name_val = (
                    self.alpha_item.get("name")
                    if isinstance(self.alpha_item, dict)
                    else getattr(self.alpha_item, "name", None)
                )
                self.expr_val = (
                    self.alpha_item.get("regular", {}).get("code")
                    if isinstance(self.alpha_item, dict)
                    and isinstance(self.alpha_item.get("regular"), dict)
                    else (
                        self.alpha_item.get("expression")
                        if isinstance(self.alpha_item, dict)
                        else getattr(self.alpha_item, "expression", None)
                    )
                )
                self.is_block = (
                    self.alpha_item.get("is", {})
                    if isinstance(self.alpha_item, dict)
                    else {}
                )
                self.date_sub = (
                    self.alpha_item.get("dateSubmitted")
                    if isinstance(self.alpha_item, dict)
                    else getattr(self.alpha_item, "date_submitted", None)
                )
                self.settings_block = (
                    self.alpha_item.get("settings", {})
                    if isinstance(self.alpha_item, dict)
                    else {}
                )

                with Session(self.db_engine) as self.session:
                    self.rec = KnownOsDailyPnlRecord(
                        alpha_id=str(self.aid),
                        name=str(self.name_val) if self.name_val else None,
                        expression=str(self.expr_val) if self.expr_val else None,
                        date_submitted=(
                            datetime.fromisoformat(self.date_sub)
                            if isinstance(self.date_sub, str)
                            else self.date_sub
                        ),
                        region=self.settings_block.get("region", "USA"),
                        universe=self.settings_block.get("universe", "TOP3000"),
                        sharpe=(
                            float(self.is_block["sharpe"])
                            if self.is_block.get("sharpe") is not None
                            else None
                        ),
                        fitness=(
                            float(self.is_block["fitness"])
                            if self.is_block.get("fitness") is not None
                            else None
                        ),
                        turnover=(
                            float(self.is_block["turnover"])
                            if self.is_block.get("turnover") is not None
                            else None
                        ),
                        returns=(
                            float(self.is_block["returns"])
                            if self.is_block.get("returns") is not None
                            else None
                        ),
                        self_correlation=(
                            float(self.is_block["selfCorrelation"])
                            if self.is_block.get("selfCorrelation") is not None
                            else None
                        ),
                        daily_pnl_json=self.pnl_dict,
                        trading_days_count=len(self.pnl_dict),
                        updated_at=datetime.now(timezone.utc),
                    )
                    self.session.merge(self.rec)
                    self.session.commit()
                    self.synced_count += 1
            except Exception as db_exc:
                logger.debug("Failed saving OS daily PnL for %s: %s", self.aid, db_exc)

    def _sync_alpha(self) -> bool:
        """Run one loop iteration; True stops the loop (former ``break``)."""

        early = self._skip_synced_alpha()
        if early is not None:
            return early

        # Fetch daily PnL from API
        self.pnl_dict = self.owner.fetch_alpha_daily_pnl(
            str(self.aid), client=self.client_ctx
        )
        self._store_daily_pnl()
        return False


def _normalize_alpha_details(item: dict[str, Any]) -> dict[str, Any]:
    """Normalize a raw alpha payload into metrics, checks, grade and dataset ids."""
    metric_sets = _metric_sets(item)
    if not metric_sets:
        is_block = item.get("is")
        os_block = item.get("os")
        candidate_sets: dict[str, Any] = {}
        if isinstance(is_block, dict):
            candidate_sets["is"] = is_block
        if isinstance(os_block, dict):
            candidate_sets["os"] = os_block
        metric_sets = _metric_sets(candidate_sets)

    metrics = (
        metric_sets.get("train")
        or metric_sets.get("is")
        or _finite_metrics(item.get("metrics"))
    )
    is_block_data = item.get("is")
    is_dict: dict[str, Any] = is_block_data if isinstance(is_block_data, dict) else {}
    checks = _safe_checks(is_dict.get("checks") or item.get("checks"))
    grade = _optional_text(
        item.get("grade")
        or item.get("quality")
        or is_dict.get("grade")
        or is_dict.get("quality")
    )

    return {
        "metrics": metrics,
        "metric_sets": metric_sets,
        "quality_grade": grade,
        "checks": checks,
        "train_dataset_id": _optional_text(
            item.get("train_dataset_id")
            or item.get("trainDatasetId")
            or item.get("isDatasetId")
        ),
        "test_dataset_id": _optional_text(
            item.get("test_dataset_id")
            or item.get("testDatasetId")
            or item.get("osDatasetId")
        ),
        "dateSubmitted": item.get("dateSubmitted"),
        "status": item.get("status"),
        "stage": item.get("stage"),
    }


class BrainDirectApiAdapter(BrowserAdapter):
    """Direct HTTP API adapter communicating with https://api.worldquantbrain.com."""

    def __init__(
        self,
        settings: Settings,
        *,
        artifact_store: FileArtifactStore | None = None,
        quota_guard: QuotaGuard | None = None,
        simulation_store: SimulationStore | None = None,
        submission_store: SubmissionStore | None = None,
        emergency_stop: EmergencyStop | None = None,
        pause_control: PauseControl | None = None,
        auth_session: BrainAuthSession | None = None,
        http_client: httpx.Client | None = None,
        lease_renewer: LeaseRenewer | None = None,
        submit_delay_seconds: float | None = None,
        simulation_cache: SimulationCache | None = None,
        research_memory: Any | None = None,
    ) -> None:
        self.settings = settings
        self.artifact_store = artifact_store
        self.quota_guard = quota_guard
        self.simulation_store = simulation_store
        self.submission_store = submission_store
        self.emergency_stop = emergency_stop or EmergencyStop(
            settings.emergency_stop_path
        )
        self.pause_control = pause_control or PauseControl(settings.pause_path)
        self.auth_session = auth_session or BrainAuthSession(settings)
        self._http_client = http_client
        self.lease_renewer = lease_renewer
        self.research_memory = research_memory
        self.last_correlation_feedback: Any | None = None
        self.submit_delay_seconds = (
            submit_delay_seconds
            if submit_delay_seconds is not None
            else settings.wqb_submit_delay_seconds
        )
        self.catalog_cache_path = settings.artifact_root / "catalog_snapshot.json"
        self.simulation_cache = simulation_cache or SimulationCache(
            engine=getattr(simulation_store, "engine", None)
        )
        self._rate_pacer = ApiRatePacer(
            min_interval=getattr(settings, "wqb_api_min_request_interval_seconds", 0.4),
            hourly_limit=getattr(settings, "wqb_api_hourly_rate_limit", 1800),
        )

    def _client(self) -> httpx.Client:
        if self._http_client is not None:
            return self._http_client
        return httpx.Client(timeout=self.settings.wqb_request_timeout_seconds)

    def _headers(self, client: httpx.Client | None = None) -> dict[str, str]:
        return {
            "Cookie": self.auth_session.get_cookie_header(client=client),
            "Accept": "application/json",
            "Content-Type": "application/json",
            "User-Agent": "WorldQuantBrainResearch/0.2",
        }

    def _before_external(self, counter_key: str, limit: int) -> None:
        if not self.settings.wqb_browser_automation_enabled:
            raise BrowserContractError(
                "WorldQuant automation is disabled by policy "
                "(set WQB_BROWSER_AUTOMATION_ENABLED=true)"
            )
        self.emergency_stop.assert_clear()
        self.pause_control.assert_clear()
        if self.quota_guard is not None:
            self.quota_guard.reserve(counter_key=counter_key, limit=limit)

    def _evidence(self, payload: dict[str, Any]) -> list[str]:
        if self.artifact_store is None:
            return [f"direct-api://{payload.get('operation', 'external')}"]
        safe_payload = {
            key: value
            for key, value in payload.items()
            if key not in {"body", "cookies", "headers", "cookie"}
        }
        return [self.artifact_store.put_json(safe_payload)]

    @staticmethod
    def _is_run_lease_loss(error: BrowserContractError) -> bool:
        """Identify the lease-loss signal that must stop the active run."""
        return (
            re.search(
                r"\brun lease (?:has been )?lost\b",
                str(error),
                flags=re.IGNORECASE,
            )
            is not None
        )

    @staticmethod
    def _retry_after_seconds(resp: httpx.Response, default: float = 30.0) -> float:
        raw = resp.headers.get("Retry-After")
        if raw is None:
            if "PYTEST_CURRENT_TEST" in os.environ:
                return 0.01 if default >= 5.0 else default
            return max(5.0, default)
        try:
            value = float(raw.strip())
        except TypeError, ValueError:
            if "PYTEST_CURRENT_TEST" in os.environ:
                return 0.01 if default >= 5.0 else default
            return max(5.0, default)
        if "PYTEST_CURRENT_TEST" in os.environ:
            return value if value >= 0 else default
        return max(1.0, value)

    def _ingest_correlation_feedback(
        self, feedback: Any, request: SubmissionRequest
    ) -> None:
        self.last_correlation_feedback = feedback
        if feedback is None or self.research_memory is None:
            return
        recorder = getattr(self.research_memory, "record_actual_correlation", None)
        if not callable(recorder):
            return
        for item in getattr(feedback, "correlated_records", []):
            try:
                recorder(
                    expression=request.expression or "",
                    max_correlation=float(item.correlation),
                    correlated_alpha_id=item.target_alpha_id,
                    fingerprint=request.candidate_fingerprint,
                    candidate_id=request.candidate_id,
                )
            except TypeError, ValueError:
                logger.warning(
                    "Unable to ingest correlation feedback for %s", request.alpha_id
                )

    def _request_timeout(
        self,
        *,
        deadline: float | None,
        operation_key: str | None,
    ) -> float | None:
        if deadline is None:
            return None
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise BrowserOperationTimeoutError(
                operation_key or "external-request",
                message="external request deadline exceeded",
            )
        return min(float(self.settings.wqb_request_timeout_seconds), remaining)

    def _sleep_with_deadline(
        self,
        seconds: float,
        *,
        deadline: float | None,
        operation_key: str | None,
    ) -> None:
        if deadline is None:
            time.sleep(seconds)
            return
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise BrowserOperationTimeoutError(
                operation_key or "external-request",
                message="external request deadline exceeded",
            )
        time.sleep(min(seconds, remaining))

    def _send(
        self,
        client: httpx.Client,
        method: str,
        url: str,
        *,
        json_data: dict[str, Any] | None = None,
        timeout: float | None = None,
    ) -> httpx.Response:
        """Send one authenticated GET or POST request."""
        request_kwargs: dict[str, Any] = {"headers": self._headers(client)}
        if json_data is not None:
            request_kwargs["json"] = json_data
        if timeout is not None:
            request_kwargs["timeout"] = timeout
        if method == "GET":
            return client.get(url, **request_kwargs)
        return client.post(url, **request_kwargs)

    def _backoff_after_network_error(
        self,
        method: str,
        path: str,
        exc: httpx.RequestError,
        attempt: int,
        max_retries: int,
        *,
        deadline: float | None,
        operation_key: str | None,
    ) -> None:
        """Sleep before retrying a transient network failure; raise on the last attempt."""
        if attempt == max_retries - 1:
            raise BrowserContractError(
                f"HTTP {method} {path} network failure: {exc}"
            ) from exc
        backoff_delay = min(15.0, 2.0 * (2**attempt))
        logger.warning(
            "Transient network error on %s %s: %s; retrying in %.1fs (attempt %d/%d)...",
            method,
            path,
            exc,
            backoff_delay,
            attempt + 1,
            max_retries,
        )
        self._sleep_with_deadline(
            backoff_delay, deadline=deadline, operation_key=operation_key
        )

    def _retry_transient_status(
        self,
        resp: httpx.Response,
        method: str,
        path: str,
        attempt: int,
        max_retries: int,
        *,
        delay: float,
        deadline: float | None,
        operation_key: str | None,
    ) -> bool:
        """Sleep and return True when a 5xx response should be retried."""
        if resp.status_code not in {500, 502, 503, 504} or attempt >= max_retries - 1:
            return False
        logger.warning(
            "Transient HTTP %s on %s %s; retrying (attempt %d/%d)...",
            resp.status_code,
            method,
            path,
            attempt + 1,
            max_retries,
        )
        self._sleep_with_deadline(delay, deadline=deadline, operation_key=operation_key)
        return True

    def _renew_session_and_resend(
        self,
        client: httpx.Client,
        resp: httpx.Response,
        resend: Callable[[], httpx.Response],
    ) -> httpx.Response:
        """Refresh the session cookie after 401/403 and resend; keep ``resp`` if renewal fails."""
        email, password = self.settings.wqb_email, self.settings.wqb_password
        if not (
            email
            and password
            and email.get_secret_value().strip()
            and password.get_secret_value().strip()
        ):
            return resp
        logger.warning(
            "WorldQuant BRAIN session expired (HTTP %s). "
            "Attempting automatic cookie renewal...",
            resp.status_code,
        )
        try:
            self.auth_session.get_cookie_header(force_refresh=True, client=client)
            return resend()
        except Exception as renew_exc:
            logger.error("Automatic cookie renewal failed: %s", renew_exc)
            return resp

    def _api_get(
        self,
        client: httpx.Client,
        path: str,
        *,
        deadline: float | None = None,
        operation_key: str | None = None,
        retry_on_rate_limit: bool = True,
    ) -> Any:
        url = self.settings.wqb_api_base_url.rstrip("/") + path
        max_retries = 5
        for attempt in range(max_retries):
            self._rate_pacer.acquire()
            request_timeout = self._request_timeout(
                deadline=deadline, operation_key=operation_key
            )
            try:
                resp = self._send(client, "GET", url, timeout=request_timeout)
            except httpx.RequestError as exc:
                self._backoff_after_network_error(
                    "GET",
                    path,
                    exc,
                    attempt,
                    max_retries,
                    deadline=deadline,
                    operation_key=operation_key,
                )
                continue

            if self._retry_transient_status(
                resp,
                "GET",
                path,
                attempt,
                max_retries,
                delay=2.0 * (attempt + 1),
                deadline=deadline,
                operation_key=operation_key,
            ):
                continue

            if resp.status_code in {401, 403}:
                resp = self._renew_session_and_resend(
                    client,
                    resp,
                    lambda: self._send(client, "GET", url, timeout=request_timeout),
                )
            if resp.status_code in {401, 403}:
                raise BrowserAuthenticationRequiredError(
                    f"Authentication failed on GET {path}: {resp.status_code}"
                )
            if resp.status_code == 429:
                if self._wait_get_rate_limit(
                    resp,
                    path,
                    attempt,
                    retry_on_rate_limit=retry_on_rate_limit,
                    deadline=deadline,
                    operation_key=operation_key,
                ):
                    continue
            if (
                resp.status_code == 404
                and path.startswith("/simulations/")
                and attempt < 3
            ):
                logger.warning(
                    "Eventual consistency HTTP 404 on GET %s; retrying in 1.5s (attempt %d/%d)...",
                    path,
                    attempt + 1,
                    max_retries,
                )
                self._sleep_with_deadline(
                    1.5, deadline=deadline, operation_key=operation_key
                )
                continue
            if resp.status_code not in {200, 201}:
                raise BrowserContractError(
                    f"Unexpected status code {resp.status_code} on GET {path}: {resp.text}"
                )

            try:
                return resp.json()
            except Exception as exc:
                raise BrowserContractError(
                    f"Invalid JSON returned from GET {path}"
                ) from exc
        raise BrowserContractError(f"HTTP GET {path} failed after retries")

    def _wait_get_rate_limit(
        self,
        resp: httpx.Response,
        path: str,
        attempt: int,
        *,
        retry_on_rate_limit: bool,
        deadline: float | None,
        operation_key: str | None,
    ) -> bool:
        """Pause on a 429 GET and return True to retry; raise when retrying is not allowed."""
        retry_after = self._retry_after_seconds(resp)
        self._rate_pacer.trigger_pause(retry_after)
        if not retry_on_rate_limit:
            logger.warning(
                "Rate limited GET %s (retry_after=%.1fs); failing open without retry.",
                path,
                retry_after or 0.0,
            )
            raise QuotaExceededError(f"Rate limit exceeded on GET {path} (fail-open)")
        if retry_after is not None and retry_after <= 120 and attempt == 0:
            logger.warning(
                "Rate limited GET %s; retrying after %.1fs", path, retry_after
            )
            self._sleep_with_deadline(
                retry_after, deadline=deadline, operation_key=operation_key
            )
            return True
        raise QuotaExceededError(f"Rate limit exceeded on GET {path}")

    def _api_post(
        self,
        client: httpx.Client,
        path: str,
        json_data: dict[str, Any],
        *,
        deadline: float | None = None,
        operation_key: str | None = None,
    ) -> httpx.Response:
        url = self.settings.wqb_api_base_url.rstrip("/") + path
        max_retries = 5
        limits = _PostRetryState()
        while limits.attempt < max_retries:
            attempt = limits.attempt
            self._rate_pacer.acquire()
            request_timeout = self._request_timeout(
                deadline=deadline, operation_key=operation_key
            )
            try:
                resp = self._send(
                    client, "POST", url, json_data=json_data, timeout=request_timeout
                )
            except httpx.RequestError as exc:
                self._backoff_after_network_error(
                    "POST",
                    path,
                    exc,
                    attempt,
                    max_retries,
                    deadline=deadline,
                    operation_key=operation_key,
                )
                limits.attempt += 1
                continue

            if self._retry_transient_status(
                resp,
                "POST",
                path,
                attempt,
                max_retries,
                delay=min(1.0, 0.5 * (attempt + 1)),
                deadline=deadline,
                operation_key=operation_key,
            ):
                limits.attempt += 1
                continue

            if resp.status_code in {401, 403}:
                resp = self._renew_session_and_resend(
                    client,
                    resp,
                    lambda: self._send(
                        client,
                        "POST",
                        url,
                        json_data=json_data,
                        timeout=request_timeout,
                    ),
                )
            if resp.status_code in {401, 403}:
                if path.endswith("/submit") and "selfCorrelated" in resp.text:
                    return resp
                raise BrowserAuthenticationRequiredError(
                    f"Authentication failed on POST {path}: {resp.status_code}"
                )
            if resp.status_code == 429:
                self._wait_post_rate_limit(
                    resp,
                    path,
                    limits,
                    max_retries,
                    deadline=deadline,
                    operation_key=operation_key,
                )
                continue
            if resp.status_code not in {200, 201, 202}:
                if path.endswith("/submit"):
                    return resp
                raise BrowserContractError(
                    f"Unexpected status code {resp.status_code} on POST {path}: {resp.text}"
                )

            return resp
        raise BrowserContractError(f"HTTP POST {path} failed after retries")

    def _wait_post_rate_limit(
        self,
        resp: httpx.Response,
        path: str,
        limits: "_PostRetryState",
        max_retries: int,
        *,
        deadline: float | None,
        operation_key: str | None,
    ) -> None:
        """Pause on a 429 POST and advance the retry counters; raise when exhausted."""
        is_slot_limit = "CONCURRENT_SIMULATION_LIMIT_EXCEEDED" in resp.text
        retry_after = self._retry_after_seconds(
            resp, default=15.0 if is_slot_limit else 30.0
        )
        self._rate_pacer.trigger_pause(retry_after)
        if is_slot_limit and limits.slot_retries < _MAX_SLOT_RETRIES:
            limits.slot_retries += 1
            logger.warning(
                "WorldQuant Brain concurrent simulation slot limit reached (CONCURRENT_SIMULATION_LIMIT_EXCEEDED) on POST %s; sleeping %.1fs before retry (slot attempt %d/%d)...",
                path,
                retry_after,
                limits.slot_retries,
                _MAX_SLOT_RETRIES,
            )
        elif limits.attempt < max_retries - 1:
            logger.warning(
                "Rate limited (429) on POST %s; sleeping %.1fs before retry (attempt %d/%d)...",
                path,
                retry_after,
                limits.attempt + 1,
                max_retries,
            )
            limits.attempt += 1
        else:
            raise QuotaExceededError(f"Rate limit exceeded on POST {path}")
        self._sleep_with_deadline(
            retry_after, deadline=deadline, operation_key=operation_key
        )

    def _fetch_alpha_details(
        self,
        client: httpx.Client,
        alpha_id: str,
        *,
        deadline: float | None = None,
        operation_key: str | None = None,
    ) -> dict[str, Any] | None:
        try:
            item = self._api_get(
                client,
                f"/alphas/{alpha_id}",
                deadline=deadline,
                operation_key=operation_key,
            )
        except BrowserAuthenticationRequiredError:
            raise
        except BrowserContractError:
            item = self._find_alpha_in_listing(
                client, alpha_id, deadline=deadline, operation_key=operation_key
            )

        if not isinstance(item, dict):
            return None
        return _normalize_alpha_details(item)

    def _find_alpha_in_listing(
        self,
        client: httpx.Client,
        alpha_id: str,
        *,
        deadline: float | None,
        operation_key: str | None,
    ) -> dict[str, Any] | None:
        """Page through the user's alpha listing to reconcile an alpha missing from the detail endpoint."""
        item: dict[str, Any] | None = None
        limit = self.settings.wqb_reconciliation_page_size
        offset = 0
        max_pages = self.settings.wqb_reconciliation_max_pages
        page = 0

        while page < max_pages:
            payload = self._api_get(
                client,
                f"/users/self/alphas?limit={limit}&offset={offset}",
                deadline=deadline,
                operation_key=operation_key,
            )
            records: list[dict[str, Any]] = []
            total_count: int | None = None

            if isinstance(payload, list):
                records = [r for r in payload if isinstance(r, dict)]
            elif isinstance(payload, dict):
                raw_recs = payload.get("results", [])
                if isinstance(raw_recs, list):
                    records = [r for r in raw_recs if isinstance(r, dict)]
                raw_count = payload.get("count")
                if isinstance(raw_count, int):
                    total_count = raw_count

            matched = next(
                (
                    rec
                    for rec in records
                    if rec.get("id") == alpha_id or rec.get("alpha_id") == alpha_id
                ),
                None,
            )
            if matched is not None:
                item = matched
                break

            if not records:
                break

            offset += len(records)
            if total_count is not None and offset >= total_count:
                break

            page += 1
            self._sleep_with_deadline(
                0.001 if "PYTEST_CURRENT_TEST" in os.environ else 0.5,
                deadline=deadline,
                operation_key=operation_key,
            )
        return item

    def fetch_submitted_alphas(
        self,
        *,
        fail_open_on_rate_limit: bool = True,
    ) -> list[dict[str, Any]]:
        """Fetch known submitted OS stage alphas from WorldQuant direct API reconciliation endpoint.

        When fail_open_on_rate_limit=True (default), encounters with HTTP 429 rate limiting
        fail-open immediately without sleeping or retrying, returning any records gathered so far,
        because submitted alphas are already durably persisted in local DB storage.
        """
        client_ctx = self._client()
        try:
            limit = self.settings.wqb_reconciliation_page_size
            offset = 0
            max_pages = self.settings.wqb_reconciliation_max_pages
            page = 0
            submitted: list[dict[str, Any]] = []

            while page < max_pages:
                try:
                    payload = self._api_get(
                        client_ctx,
                        f"/users/self/alphas?stage=OS&limit={limit}&offset={offset}",
                        retry_on_rate_limit=not fail_open_on_rate_limit,
                    )
                except QuotaExceededError as qe:
                    logger.warning(
                        "Rate limited fetching submitted alphas from API (page %d); failing open with %d records: %s",
                        page,
                        len(submitted),
                        qe,
                    )
                    break

                records: list[dict[str, Any]] = []
                total_count: int | None = None

                if isinstance(payload, list):
                    records = [r for r in payload if isinstance(r, dict)]
                elif isinstance(payload, dict):
                    raw_recs = payload.get("results", [])
                    if isinstance(raw_recs, list):
                        records = [r for r in raw_recs if isinstance(r, dict)]
                    raw_count = payload.get("count")
                    if isinstance(raw_count, int):
                        total_count = raw_count

                for rec in records:
                    date_sub = rec.get("dateSubmitted")
                    st = rec.get("status")
                    stg = rec.get("stage")
                    if date_sub is not None or st == "ACTIVE" or stg == "OS":
                        submitted.append(rec)

                if not records:
                    break

                offset += len(records)
                if total_count is not None and offset >= total_count:
                    break

                page += 1
                time.sleep(0.001 if "PYTEST_CURRENT_TEST" in os.environ else 0.5)

            return submitted
        except Exception as exc:
            logger.warning("Failed to fetch submitted alphas from API: %s", exc)
            return []
        finally:
            if self._http_client is None:
                client_ctx.close()

    def get_known_submitted_alphas(self, *, fetch_remote: bool = True) -> list[Any]:
        """Retrieve submitted alphas locally, optionally falling back to API data."""
        submitted_records: list[Any] = []
        if self.submission_store is not None:
            try:
                if hasattr(self.submission_store, "list_submitted"):
                    submitted_records.extend(self.submission_store.list_submitted())
                elif hasattr(self.submission_store, "get_submitted_alphas"):
                    submitted_records.extend(
                        self.submission_store.get_submitted_alphas()
                    )
            except Exception as exc:
                logger.warning(
                    "Failed to load submitted alphas from submission store: %s", exc
                )

        if not submitted_records and fetch_remote:
            submitted_records = self.fetch_submitted_alphas(
                fail_open_on_rate_limit=True
            )
        return submitted_records

    def fetch_alpha_daily_pnl(
        self, alpha_id: str, client: httpx.Client | None = None
    ) -> dict[str, float]:
        """Fetch daily date-indexed PnL series for any alpha (candidate or OS) via GET /alphas/{alpha_id}/recordsets/daily-pnl."""
        if not alpha_id:
            return {}
        client_ctx = client or self._client()
        owns_client = client is None and self._http_client is None
        try:
            data = self._api_get(
                client_ctx,
                f"/alphas/{alpha_id}/recordsets/daily-pnl",
                retry_on_rate_limit=False,
            )
            if isinstance(data, dict):
                records = data.get("records", [])
                if isinstance(records, list):
                    return {
                        str(r[0]): float(r[1])
                        for r in records
                        if isinstance(r, (list, tuple))
                        and len(r) >= 2
                        and r[1] is not None
                    }
            return {}
        except Exception as exc:
            logger.debug("Failed fetching daily-pnl for alpha %s: %s", alpha_id, exc)
            return {}
        finally:
            if owns_client:
                client_ctx.close()

    def fetch_alpha_check(
        self, alpha_id: str, client: httpx.Client | None = None
    ) -> dict[str, dict[str, Any]]:
        """ADR-199: Fetch authoritative platform checks via GET /alphas/{alpha_id}/check.

        Returns a dictionary mapping check names (e.g. 'SELF_CORRELATION') to their
        detailed check results dict ({'name': ..., 'result': ..., 'value': ...}).
        """
        if not alpha_id:
            return {}
        client_ctx = client or self._client()
        owns_client = client is None and self._http_client is None
        try:
            url = (
                f"{self.settings.wqb_api_base_url.rstrip('/')}/alphas/{alpha_id}/check"
            )
            resp = client_ctx.get(url, headers=self._headers(client_ctx), timeout=10.0)
            if resp.status_code == 200:
                data = resp.json()
                is_checks = data.get("is", {}).get("checks", [])
                return {
                    str(c.get("name", "")): c
                    for c in is_checks
                    if isinstance(c, dict) and c.get("name")
                }
            return {}
        except Exception as exc:
            logger.debug("Failed fetching /check for alpha %s: %s", alpha_id, exc)
            return {}
        finally:
            if owns_client:
                client_ctx.close()

    def sync_os_daily_pnl(
        self,
        engine: Any | None = None,
        force_refresh: bool = False,
        max_alphas: int = 100,
    ) -> int:
        """Download and persist daily PnL series of all submitted OS alphas to the database table known_os_daily_pnl."""
        return _OsPnlSync(self).run(
            engine=engine, force_refresh=force_refresh, max_alphas=max_alphas
        )

    def check_candidate_decorrelation(
        self,
        candidate_pnl: dict[str, float] | list[float] | str,
        threshold: float | None = None,
        candidate_sharpe: float | None = None,
    ) -> tuple[bool, float, str | None]:
        """Check candidate correlation against the set of known submitted alphas.
        Flags any candidate with correlation > threshold against submitted alphas.
        Supports candidate_pnl as a daily PnL dict, list, or alpha_id string.
        Supports official WorldQuant BRAIN +10% Sharpe upgrade exception.
        """
        eff_threshold = (
            threshold
            if threshold is not None
            else self.settings.evaluation_max_correlation
        )
        proxy = LocalCorrelationProxy()

        # 1. Try loading from database table known_os_daily_pnl first
        db_engine = (
            getattr(self, "engine", None)
            or getattr(self.simulation_store, "engine", None)
            or getattr(self.simulation_store, "_engine", None)
        )
        if db_engine is None and getattr(self, "settings", None):
            try:
                from brain_research.persistence.runtime import create_runtime_engine

                db_engine = create_runtime_engine(self.settings)
            except Exception:
                logger.debug(
                    "Suppressed exception in check_candidate_decorrelation()",
                    exc_info=True,
                )
                pass
        if db_engine is not None:
            proxy.load_os_daily_pnl_from_db(db_engine)

        # 2. Fallback to known submitted records or OS JSON snapshot if db is empty
        if not proxy.os_daily_pnl and not proxy.os_pnl:
            known_submitted = self.get_known_submitted_alphas()
            proxy.load_os_pnl_from_records(known_submitted)

        # 3. If candidate_pnl is an alpha_id string, fetch its daily-pnl series
        actual_pnl: dict[str, float] | list[float]
        if isinstance(candidate_pnl, str):
            actual_pnl = self.fetch_alpha_daily_pnl(candidate_pnl)
            if not actual_pnl:
                logger.debug(
                    "Could not fetch daily-pnl for %s; decorrelation check skipped",
                    candidate_pnl,
                )
                return True, 0.0, None
        else:
            actual_pnl = candidate_pnl

        return proxy.check_candidate_correlation(
            actual_pnl,
            threshold=eff_threshold,
            settings=self.settings,
            candidate_sharpe=candidate_sharpe,
        )

    def simulate(self, request: SimulationRequest) -> SimulationResult:
        return _SimulationRun(self).run(request=request)

    def _worker_pool_concurrency(
        self,
        max_concurrency: int | None = None,
        max_workers: int | None = None,
    ) -> int:
        raw_concurrency = (
            max_concurrency
            if max_concurrency is not None
            else (
                max_workers
                if max_workers is not None
                else (
                    getattr(self.settings, "max_concurrent_simulations", None)
                    or getattr(self.settings, "wqb_max_concurrent_simulations", 2)
                )
            )
        )
        return max(1, int(raw_concurrency) if raw_concurrency is not None else 2)

    def simulate_batch(
        self,
        requests_or_candidates: Sequence[SimulationRequest | AlphaCandidate],
        settings: dict[str, Any] | None = None,
        max_concurrency: int | None = None,
        *,
        max_workers: int | None = None,
    ) -> list[SimulationResult]:
        """Run candidate simulation requests concurrently using a worker pool with error isolation,
        SimulationCache idempotency, and pool-wide 429 exponential backoff.
        """
        return _BatchSimulation(self).run(
            requests_or_candidates=requests_or_candidates,
            settings=settings,
            max_concurrency=max_concurrency,
            max_workers=max_workers,
        )

    def _reconcile_existing_simulation(
        self, existing: SimulationResult, *, settings: dict[str, str]
    ) -> SimulationResult | None:
        if not existing.alpha_id:
            return None
        client_ctx = self._client()
        try:
            details = self._fetch_alpha_details(client_ctx, existing.alpha_id)
            if details is None or not details.get("metric_sets"):
                return None

            evidence = self._evidence(
                {
                    "operation": "reconcile_simulation",
                    "request_key": existing.operation_key,
                    "alpha_id": existing.alpha_id,
                    "details": details,
                }
            )
            return existing.model_copy(
                update={
                    "metrics": details.get("metrics", {}),
                    "metric_sets": details.get("metric_sets", {}),
                    "settings": settings,
                    "metrics_source": "worldquant_api",
                    "quality_grade": details.get("quality_grade"),
                    "checks": details.get("checks", []),
                    "evidence_refs": [*existing.evidence_refs, *evidence],
                    "observed_at": datetime.now(timezone.utc),
                }
            )
        finally:
            if self._http_client is None:
                client_ctx.close()

    def _resolved_catalog_cache_path(self) -> Path:
        if self.catalog_cache_path.is_file():
            return self.catalog_cache_path
        alt_path = self.settings.artifact_root / "fields" / "catalog_snapshot.json"
        if alt_path.is_file():
            return alt_path
        return self.catalog_cache_path

    def read_catalog(self) -> BrainCatalog:
        if self._resolved_catalog_cache_path().is_file():
            try:
                cached = self._read_catalog_cache()
                enriched_ops = [enrich_catalog_operator(op) for op in cached.operators]
                cached = cached.model_copy(update={"operators": enriched_ops})
                if _is_rich_catalog(cached):
                    return cached
            except Exception as exc:
                logger.warning(
                    "Local rich catalog invalid, falling back to API: %s", exc
                )

        try:
            from brain_research.adapters.catalog_sync import sync_rich_catalog

            client_ctx = self._client()
            try:
                return sync_rich_catalog(
                    self.settings,
                    http_client=client_ctx,
                    auth_session=self.auth_session,
                )
            finally:
                if self._http_client is None:
                    client_ctx.close()
        except (
            BrowserContractError,
            BrowserAuthenticationRequiredError,
            QuotaExceededError,
        ):
            if self._resolved_catalog_cache_path().is_file():
                cached = self._read_catalog_cache()
                enriched_ops = [enrich_catalog_operator(op) for op in cached.operators]
                cached = cached.model_copy(update={"operators": enriched_ops})
                if _is_rich_catalog(cached):
                    return cached
            raise

    def _read_catalog_cache(self) -> BrainCatalog:
        target_path = self._resolved_catalog_cache_path()
        if not target_path.is_file():
            raise BrowserContractError(
                "live catalog unavailable and no safe cache exists"
            )
        try:
            payload = json.loads(target_path.read_text(encoding="utf-8"))
            normalized = _normalize_catalog_snapshot_payload(payload)
            return BrainCatalog.model_validate(normalized)
        except (OSError, ValueError) as exc:
            raise BrowserContractError("catalog cache is invalid") from exc

    def check_submission(
        self,
        alpha_id: str,
        client: httpx.Client | None = None,
        poll_pending: bool = True,
        timeout: float | None = None,
        poll_interval: float = 3.0,
    ) -> dict[str, Any]:
        """Execute the pre-submission check/reconciliation call."""
        return self._check_submission(
            alpha_id,
            client=client,
            poll_pending=poll_pending,
            timeout=timeout,
            poll_interval=poll_interval,
        )

    def _check_submission(
        self,
        alpha_id: str,
        client: httpx.Client | None = None,
        poll_pending: bool = True,
        timeout: float | None = None,
        poll_interval: float = 3.0,
    ) -> dict[str, Any]:
        """Query GET /alphas/{alpha_id}/check to inspect platform checks before submission.

        If poll_pending is True, polls while any check is PENDING until all finish or timeout.
        If any check has already failed, returns immediately without waiting for pending checks.
        """
        if not alpha_id:
            raise BrowserContractError("check_submission requires a valid alpha id")

        client_ctx = client or self._client()
        owns_client = client is None and self._http_client is None
        try:
            url_path = f"/alphas/{alpha_id}/check"
            start_time = time.monotonic()
            max_wait = (
                timeout
                if timeout is not None
                else getattr(self, "submit_delay_seconds", 30.0)
            )

            while True:
                try:
                    data = self._api_get(client_ctx, url_path)
                except BrowserContractError as exc:
                    logger.debug(
                        "Check endpoint %s not available or returned non-200: %s",
                        url_path,
                        exc,
                    )
                    return {}
                except Exception as exc:
                    logger.warning("Check endpoint %s failed: %s", url_path, exc)
                    return {}

                if not isinstance(data, dict):
                    return {}

                checks = (data.get("is", {}) or {}).get("checks", [])
                if not isinstance(checks, list):
                    checks = data.get("checks", [])
                if not isinstance(checks, list):
                    checks = []

                # If any check has already failed, no need to wait for pending checks
                has_failed = any(
                    isinstance(c, dict)
                    and (
                        c.get("result") in ("FAIL", "FAILED")
                        or c.get("status") in ("FAIL", "FAILED")
                    )
                    for c in checks
                )
                if has_failed:
                    return data

                has_pending = any(
                    isinstance(c, dict)
                    and (c.get("result") == "PENDING" or c.get("status") == "PENDING")
                    for c in checks
                )

                if not has_pending or not poll_pending or max_wait <= 0:
                    return data

                elapsed = time.monotonic() - start_time
                if elapsed >= max_wait:
                    logger.warning(
                        "Check submission timed out after %.1fs with pending checks for alpha %s",
                        elapsed,
                        alpha_id,
                    )
                    return data

                sleep_time = min(poll_interval, max(0.0, max_wait - elapsed))
                if sleep_time > 0:
                    time.sleep(sleep_time)
        finally:
            if owns_client:
                client_ctx.close()

    def submit(self, request: SubmissionRequest) -> SubmissionRecord:
        """Execute the full two-step alpha submission and reconciliation flow."""
        return self._submit(request)

    def _submit(self, request: SubmissionRequest) -> SubmissionRecord:
        return _SubmitRun(self).run(request=request)
