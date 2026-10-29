"""Adapter batch: _SimulationWorker, _BatchSimulation."""

from __future__ import annotations

import logging
import os
import time
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextvars import copy_context
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any

from brain_research.adapters.direct_api.client import (
    _PoolRateLimiter,
)
from brain_research.application.contracts import (
    BrowserAuthenticationRequiredError,
    BrowserContractError,
    BrowserOperationTimeoutError,
)
from brain_research.application.tracing import get_active_trace_context
from brain_research.application.tracing_core import LangfuseTracer
from brain_research.application.tracing_names import OBS_SIMULATE
from brain_research.application.tracing_scores import simulation_status
from brain_research.domain.models import AlphaCandidate
from brain_research.domain.models_core import (
    DEFAULT_SIMULATION_SETTINGS,
    ExecutionMode,
    ExternalOperationStatus,
)
from brain_research.domain.models_execution import SimulationRequest, SimulationResult
from brain_research.persistence.runtime import (
    EmergencyStopError,
    QuotaExceededError,
    RunPausedError,
)
from brain_research.persistence.simulation_cache import (
    compute_ast_fingerprint,
    compute_settings_hash,
)

if TYPE_CHECKING:
    from brain_research.adapters.direct_api.adapter import BrainDirectApiAdapter

logger = logging.getLogger(__name__)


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
            name=OBS_SIMULATE,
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
                **simulation_status(
                    result_obj.candidate_id,
                    str(getattr(result_obj.status, "value", result_obj.status)),
                    alpha_id=result_obj.alpha_id,
                    error_code=result_obj.error_code,
                    checks=result_obj.checks,
                ),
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
                    name=OBS_SIMULATE,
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
                                **simulation_status(
                                    req.candidate_id,
                                    str(
                                        getattr(
                                            self.reused_res.status,
                                            "value",
                                            self.reused_res.status,
                                        )
                                    ),
                                    alpha_id=self.reused_res.alpha_id,
                                    error_code=self.reused_res.error_code,
                                    checks=self.reused_res.checks,
                                    cached=True,
                                ),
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
