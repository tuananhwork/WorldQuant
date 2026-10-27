"""Adapter simulation: _SimulationRun."""

from __future__ import annotations

import logging
import time
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any

from brain_research.adapters.direct_api.catalog import (
    _optional_text,
)
from brain_research.adapters.direct_api.simulation import _finite_metrics, _metric_sets
from brain_research.application.contracts import (
    BrowserAuthenticationRequiredError,
    BrowserContractError,
    BrowserOperationTimeoutError,
)
from brain_research.domain.models_core import (
    EvidenceProvenance,
    ExecutionMode,
    ExternalOperationStatus,
    FitnessMode,
)
from brain_research.domain.models_execution import SimulationRequest, SimulationResult
from brain_research.domain.simulation_settings import _normalize_settings
from brain_research.persistence.simulation_cache import (
    compute_ast_fingerprint,
    compute_settings_hash,
)

if TYPE_CHECKING:
    from brain_research.adapters.direct_api.adapter import BrainDirectApiAdapter

logger = logging.getLogger(__name__)


# The platform marks some ERROR outcomes as retryable in its own message; resubmit a bounded
# number of times instead of discarding a candidate that already cost an LLM generation.
_MAX_TRANSIENT_RESUBMITS = 2
_RETRYABLE_MARKER = "please try again"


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
        self.transient_resubmits = 0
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
            # [FALLBACK:TRANSIENT_RESUBMIT] Platform asked the caller to retry: resubmit
            # and keep polling; only the final outcome is persisted.
            if (
                self.status != "CANCELLED"
                and _RETRYABLE_MARKER in str(self.reason).lower()
                and self.transient_resubmits < _MAX_TRANSIENT_RESUBMITS
            ):
                self.transient_resubmits += 1
                logger.warning(
                    "Simulation %s reported a retryable platform error; resubmitting (%d/%d)",
                    self.sim_id,
                    self.transient_resubmits,
                    _MAX_TRANSIENT_RESUBMITS,
                )
                self.sim_id = None
                self.post_deadline = time.monotonic() + self.post_timeout
                self._submit_simulation()
                return None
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
