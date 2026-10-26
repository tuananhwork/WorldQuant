"""Direct HTTP API adapter for WorldQuant BRAIN simulation and catalog access."""

from __future__ import annotations

import json
import logging
import os
import re
import time
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextvars import copy_context
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx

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
                request_kwargs: dict[str, Any] = {"headers": self._headers(client)}
                if request_timeout is not None:
                    request_kwargs["timeout"] = request_timeout
                resp = client.get(url, **request_kwargs)
            except httpx.RequestError as exc:
                if attempt == max_retries - 1:
                    raise BrowserContractError(
                        f"HTTP GET {path} network failure: {exc}"
                    ) from exc
                backoff_delay = min(15.0, 2.0 * (2**attempt))
                logger.warning(
                    "Transient network error on GET %s: %s; retrying in %.1fs (attempt %d/%d)...",
                    path,
                    exc,
                    backoff_delay,
                    attempt + 1,
                    max_retries,
                )
                self._sleep_with_deadline(
                    backoff_delay,
                    deadline=deadline,
                    operation_key=operation_key,
                )
                continue

            if resp.status_code in {500, 502, 503, 504} and attempt < max_retries - 1:
                logger.warning(
                    "Transient HTTP %s on GET %s; retrying (attempt %d/%d)...",
                    resp.status_code,
                    path,
                    attempt + 1,
                    max_retries,
                )
                self._sleep_with_deadline(
                    2.0 * (attempt + 1),
                    deadline=deadline,
                    operation_key=operation_key,
                )
                continue

            if resp.status_code in {401, 403}:
                if (
                    self.settings.wqb_email
                    and self.settings.wqb_password
                    and self.settings.wqb_email.get_secret_value().strip()
                    and self.settings.wqb_password.get_secret_value().strip()
                ):
                    logger.warning(
                        "WorldQuant BRAIN session expired (HTTP %s). "
                        "Attempting automatic cookie renewal...",
                        resp.status_code,
                    )
                    try:
                        self.auth_session.get_cookie_header(
                            force_refresh=True, client=client
                        )
                        request_kwargs = {"headers": self._headers(client)}
                        if request_timeout is not None:
                            request_kwargs["timeout"] = request_timeout
                        resp = client.get(url, **request_kwargs)
                    except Exception as renew_exc:
                        logger.error("Automatic cookie renewal failed: %s", renew_exc)

            if resp.status_code in {401, 403}:
                raise BrowserAuthenticationRequiredError(
                    f"Authentication failed on GET {path}: {resp.status_code}"
                )
            if resp.status_code == 429:
                retry_after = self._retry_after_seconds(resp)
                self._rate_pacer.trigger_pause(retry_after)
                if not retry_on_rate_limit:
                    logger.warning(
                        "Rate limited GET %s (retry_after=%.1fs); failing open without retry.",
                        path,
                        retry_after or 0.0,
                    )
                    raise QuotaExceededError(
                        f"Rate limit exceeded on GET {path} (fail-open)"
                    )
                if retry_after is not None and retry_after <= 120 and attempt == 0:
                    logger.warning(
                        "Rate limited GET %s; retrying after %.1fs", path, retry_after
                    )
                    self._sleep_with_deadline(
                        retry_after,
                        deadline=deadline,
                        operation_key=operation_key,
                    )
                    continue
                raise QuotaExceededError(f"Rate limit exceeded on GET {path}")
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
                    1.5,
                    deadline=deadline,
                    operation_key=operation_key,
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
        slot_retries = 0
        max_slot_retries = 6
        attempt = 0
        while attempt < max_retries:
            self._rate_pacer.acquire()
            request_timeout = self._request_timeout(
                deadline=deadline, operation_key=operation_key
            )
            try:
                request_kwargs: dict[str, Any] = {
                    "json": json_data,
                    "headers": self._headers(client),
                }
                if request_timeout is not None:
                    request_kwargs["timeout"] = request_timeout
                resp = client.post(url, **request_kwargs)
            except httpx.RequestError as exc:
                if attempt == max_retries - 1:
                    raise BrowserContractError(
                        f"HTTP POST {path} network failure: {exc}"
                    ) from exc
                backoff_delay = min(15.0, 2.0 * (2**attempt))
                logger.warning(
                    "Transient network error on POST %s: %s; retrying in %.1fs (attempt %d/%d)...",
                    path,
                    exc,
                    backoff_delay,
                    attempt + 1,
                    max_retries,
                )
                self._sleep_with_deadline(
                    backoff_delay,
                    deadline=deadline,
                    operation_key=operation_key,
                )
                attempt += 1
                continue

            if resp.status_code in {500, 502, 503, 504} and attempt < max_retries - 1:
                logger.warning(
                    "Transient HTTP %s on POST %s; retrying (attempt %d/%d)...",
                    resp.status_code,
                    path,
                    attempt + 1,
                    max_retries,
                )
                self._sleep_with_deadline(
                    min(1.0, 0.5 * (attempt + 1)),
                    deadline=deadline,
                    operation_key=operation_key,
                )
                attempt += 1
                continue

            if resp.status_code in {401, 403}:
                if (
                    self.settings.wqb_email
                    and self.settings.wqb_password
                    and self.settings.wqb_email.get_secret_value().strip()
                    and self.settings.wqb_password.get_secret_value().strip()
                ):
                    logger.warning(
                        "WorldQuant BRAIN session expired (HTTP %s). "
                        "Attempting automatic cookie renewal...",
                        resp.status_code,
                    )
                    try:
                        self.auth_session.get_cookie_header(
                            force_refresh=True, client=client
                        )
                        request_kwargs = {
                            "json": json_data,
                            "headers": self._headers(client),
                        }
                        if request_timeout is not None:
                            request_kwargs["timeout"] = request_timeout
                        resp = client.post(url, **request_kwargs)
                    except Exception as renew_exc:
                        logger.error("Automatic cookie renewal failed: %s", renew_exc)

            if resp.status_code in {401, 403}:
                if path.endswith("/submit") and "selfCorrelated" in resp.text:
                    return resp
                raise BrowserAuthenticationRequiredError(
                    f"Authentication failed on POST {path}: {resp.status_code}"
                )
            if resp.status_code == 429:
                is_slot_limit = "CONCURRENT_SIMULATION_LIMIT_EXCEEDED" in resp.text
                retry_after = self._retry_after_seconds(
                    resp, default=15.0 if is_slot_limit else 30.0
                )
                self._rate_pacer.trigger_pause(retry_after)
                if is_slot_limit and slot_retries < max_slot_retries:
                    slot_retries += 1
                    logger.warning(
                        "WorldQuant Brain concurrent simulation slot limit reached (CONCURRENT_SIMULATION_LIMIT_EXCEEDED) on POST %s; sleeping %.1fs before retry (slot attempt %d/%d)...",
                        path,
                        retry_after,
                        slot_retries,
                        max_slot_retries,
                    )
                    self._sleep_with_deadline(
                        retry_after,
                        deadline=deadline,
                        operation_key=operation_key,
                    )
                    continue
                if attempt < max_retries - 1:
                    logger.warning(
                        "Rate limited (429) on POST %s; sleeping %.1fs before retry (attempt %d/%d)...",
                        path,
                        retry_after,
                        attempt + 1,
                        max_retries,
                    )
                    self._sleep_with_deadline(
                        retry_after,
                        deadline=deadline,
                        operation_key=operation_key,
                    )
                    attempt += 1
                    continue
                raise QuotaExceededError(f"Rate limit exceeded on POST {path}")
            if resp.status_code not in {200, 201, 202}:
                if path.endswith("/submit"):
                    return resp
                raise BrowserContractError(
                    f"Unexpected status code {resp.status_code} on POST {path}: {resp.text}"
                )

            return resp
        raise BrowserContractError(f"HTTP POST {path} failed after retries")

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
            item = None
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

        if not isinstance(item, dict):
            return None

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
        is_dict: dict[str, Any] = (
            is_block_data if isinstance(is_block_data, dict) else {}
        )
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
        synced_count = 0
        db_engine = engine or getattr(self.simulation_store, "engine", None)
        # ADR-155: DB-First Strategy - Read from local submission_store first to prevent rate-limiting on startup
        known_alphas = self.get_known_submitted_alphas(fetch_remote=not force_refresh)
        if force_refresh:
            fetched = self.fetch_submitted_alphas(fail_open_on_rate_limit=True)
            if fetched:
                known_alphas = fetched

        client_ctx = self._client()
        try:
            from sqlalchemy.orm import Session

            from brain_research.persistence.models import KnownOsDailyPnlRecord

            for alpha_item in known_alphas[:max_alphas]:
                aid = (
                    alpha_item.get("id")
                    if isinstance(alpha_item, dict)
                    else getattr(alpha_item, "alpha_id", None)
                    or getattr(alpha_item, "id", None)
                )
                if not aid:
                    continue

                # Check if already cached in DB
                if not force_refresh and db_engine is not None:
                    try:
                        with Session(db_engine) as session:
                            existing = session.get(KnownOsDailyPnlRecord, str(aid))
                            if existing and existing.trading_days_count > 0:
                                synced_count += 1
                                continue
                    except Exception:
                        logger.debug(
                            "Suppressed exception in sync_os_daily_pnl()", exc_info=True
                        )
                        pass

                # Fetch daily PnL from API
                pnl_dict = self.fetch_alpha_daily_pnl(str(aid), client=client_ctx)
                if pnl_dict and db_engine is not None:
                    try:
                        name_val = (
                            alpha_item.get("name")
                            if isinstance(alpha_item, dict)
                            else getattr(alpha_item, "name", None)
                        )
                        expr_val = (
                            alpha_item.get("regular", {}).get("code")
                            if isinstance(alpha_item, dict)
                            and isinstance(alpha_item.get("regular"), dict)
                            else (
                                alpha_item.get("expression")
                                if isinstance(alpha_item, dict)
                                else getattr(alpha_item, "expression", None)
                            )
                        )
                        is_block = (
                            alpha_item.get("is", {})
                            if isinstance(alpha_item, dict)
                            else {}
                        )
                        date_sub = (
                            alpha_item.get("dateSubmitted")
                            if isinstance(alpha_item, dict)
                            else getattr(alpha_item, "date_submitted", None)
                        )
                        settings_block = (
                            alpha_item.get("settings", {})
                            if isinstance(alpha_item, dict)
                            else {}
                        )

                        with Session(db_engine) as session:
                            rec = KnownOsDailyPnlRecord(
                                alpha_id=str(aid),
                                name=str(name_val) if name_val else None,
                                expression=str(expr_val) if expr_val else None,
                                date_submitted=(
                                    datetime.fromisoformat(date_sub)
                                    if isinstance(date_sub, str)
                                    else date_sub
                                ),
                                region=settings_block.get("region", "USA"),
                                universe=settings_block.get("universe", "TOP3000"),
                                sharpe=(
                                    float(is_block["sharpe"])
                                    if is_block.get("sharpe") is not None
                                    else None
                                ),
                                fitness=(
                                    float(is_block["fitness"])
                                    if is_block.get("fitness") is not None
                                    else None
                                ),
                                turnover=(
                                    float(is_block["turnover"])
                                    if is_block.get("turnover") is not None
                                    else None
                                ),
                                returns=(
                                    float(is_block["returns"])
                                    if is_block.get("returns") is not None
                                    else None
                                ),
                                self_correlation=(
                                    float(is_block["selfCorrelation"])
                                    if is_block.get("selfCorrelation") is not None
                                    else None
                                ),
                                daily_pnl_json=pnl_dict,
                                trading_days_count=len(pnl_dict),
                                updated_at=datetime.now(timezone.utc),
                            )
                            session.merge(rec)
                            session.commit()
                            synced_count += 1
                    except Exception as db_exc:
                        logger.debug(
                            "Failed saving OS daily PnL for %s: %s", aid, db_exc
                        )
            return synced_count
        finally:
            if self._http_client is None:
                client_ctx.close()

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
        if self.simulation_store is not None:
            existing = self.simulation_store.get_simulation(request.operation_key)
            if existing is not None:
                if existing.candidate_id != request.candidate_id:
                    raise BrowserContractError(
                        "simulation operation key belongs to another candidate"
                    )
                if existing.status in {ExternalOperationStatus.SUCCEEDED, "SUCCEEDED"}:
                    if existing.alpha_id and (
                        existing.metrics_source != "worldquant_api"
                        or not {"train", "test"}.issubset(existing.metric_sets)
                    ):
                        reconciled = self._reconcile_existing_simulation(
                            existing, settings=request.settings
                        )
                        if reconciled is not None:
                            self.simulation_store.complete_simulation(reconciled)
                            return reconciled
                    if not existing.settings:
                        updated = existing.model_copy(
                            update={"settings": request.settings}
                        )
                        self.simulation_store.complete_simulation(updated)
                        return updated
                    return existing
                if existing.status in {ExternalOperationStatus.FAILED, "FAILED"}:
                    return existing
                if existing.status in {ExternalOperationStatus.PENDING, "PENDING"}:
                    pass
                else:
                    updated_existing = existing.model_copy(
                        update={
                            "status": ExternalOperationStatus.UNKNOWN_EXTERNAL_RESULT,
                            "execution_mode": ExecutionMode.UNKNOWN_EXTERNAL_RESULT,
                            "settings": request.settings,
                            "error_code": "SIMULATION_RESERVATION_REQUIRES_RECONCILIATION",
                        }
                    )
                    self.simulation_store.complete_simulation(updated_existing)
                    return updated_existing

        # Check AST fingerprint cache before reserving quota or calling API
        ast_fp = compute_ast_fingerprint(request.expression)
        set_hash = compute_settings_hash(request.settings, app_settings=self.settings)

        if ast_fp:
            cached_res = self.simulation_cache.get(ast_fp, set_hash, max_age_days=30.0)
            if (
                cached_res is not None
                and cached_res.status == ExternalOperationStatus.SUCCEEDED
            ):
                logger.info(
                    "Simulation cache hit for AST fingerprint %s (candidate %s)",
                    ast_fp[:12],
                    request.candidate_id,
                )
                evidence = [
                    f"cache://ast_fingerprint/{ast_fp}",
                    *cached_res.evidence_refs,
                ]
                reused_res = cached_res.model_copy(
                    update={
                        "operation_key": request.operation_key,
                        "candidate_id": request.candidate_id,
                        "expression": request.expression or cached_res.expression,
                        "settings": request.settings or cached_res.settings,
                        "evidence_refs": evidence,
                        "observed_at": datetime.now(timezone.utc),
                    }
                )
                if self.simulation_store is not None:
                    self.simulation_store.complete_simulation(reused_res)
                return reused_res

        self._before_external("simulation", self.settings.wqb_daily_simulation_limit)
        reservation_created = False
        if self.simulation_store is not None:
            reserved, reservation_created = self.simulation_store.reserve_simulation(
                operation_key=request.operation_key,
                candidate_id=request.candidate_id,
                settings=request.settings,
            )
            if not reservation_created:
                if reserved.candidate_id != request.candidate_id:
                    raise BrowserContractError(
                        "simulation operation key belongs to another candidate"
                    )
                if reserved.status in {ExternalOperationStatus.SUCCEEDED, "SUCCEEDED"}:
                    return reserved
                if reserved.status in {ExternalOperationStatus.FAILED, "FAILED"}:
                    return reserved
                if reserved.status in {ExternalOperationStatus.PENDING, "PENDING"}:
                    pass
                else:
                    updated_reserved = reserved.model_copy(
                        update={
                            "status": ExternalOperationStatus.UNKNOWN_EXTERNAL_RESULT,
                            "execution_mode": ExecutionMode.UNKNOWN_EXTERNAL_RESULT,
                            "error_code": "SIMULATION_RESERVATION_REQUIRES_RECONCILIATION",
                        }
                    )
                    self.simulation_store.complete_simulation(updated_reserved)
                    return updated_reserved

        client_ctx = self._client()
        sim_id: str | None = None
        timeout = (
            getattr(self.settings, "wqb_simulation_poll_timeout_seconds", 300.0)
            or 300.0
        )
        post_timeout = min(180.0, timeout)
        post_deadline = time.monotonic() + post_timeout
        try:
            normalized_settings = _normalize_settings(
                request.settings, app_settings=self.settings
            )
            payload = {
                "type": "REGULAR",
                "settings": normalized_settings,
                "regular": request.expression,
            }
            resp = self._api_post(
                client_ctx,
                "/simulations",
                payload,
                deadline=post_deadline,
                operation_key=request.operation_key,
            )
            if "Location" in resp.headers:
                loc = resp.headers["Location"].rstrip("/").split("/")[-1]
                if loc:
                    sim_id = loc

            if not sim_id:
                try:
                    resp_json = resp.json()
                    if isinstance(resp_json, dict):
                        sim_id = resp_json.get("id") or resp_json.get("simulation_id")
                except Exception:
                    logger.debug("Suppressed exception in simulate()", exc_info=True)
                    pass

            if not sim_id:
                raise BrowserContractError(
                    "Simulation submission succeeded but no simulation ID was returned"
                )

            # Reset poll deadline so queue/submit wait does not consume simulation computation timeout
            deadline = time.monotonic() + timeout

            # Exponential Backoff Async Polling Loop
            poll_interval = getattr(
                self.settings, "wqb_simulation_poll_interval_seconds", 1.0
            )
            if poll_interval <= 0:
                poll_interval = 1.0
            current_interval = min(1.0, poll_interval)
            backoff_factor = 1.5
            max_interval = 5.0

            while True:
                if time.monotonic() >= deadline:
                    raise BrowserOperationTimeoutError(request.operation_key)

                self.emergency_stop.assert_clear()
                self.pause_control.assert_clear()
                if self.lease_renewer is not None:
                    self.lease_renewer()

                poll_data = self._api_get(
                    client_ctx,
                    f"/simulations/{sim_id}",
                    deadline=deadline,
                    operation_key=request.operation_key,
                )
                if not isinstance(poll_data, dict):
                    self._sleep_with_deadline(
                        current_interval,
                        deadline=deadline,
                        operation_key=request.operation_key,
                    )
                    current_interval = min(
                        max_interval, current_interval * backoff_factor
                    )
                    continue

                status = str(poll_data.get("status", "")).upper()
                alpha_id = _optional_text(
                    poll_data.get("alpha")
                    or poll_data.get("alpha_id")
                    or poll_data.get("alphaId")
                )

                if (
                    status
                    in {"COMPLETE", "COMPLETED", "FINISHED", "SUCCESS", "SUCCEEDED"}
                    or alpha_id is not None
                ):
                    metrics: dict[str, float] = {}
                    metric_sets: dict[str, dict[str, float]] = {}
                    quality_grade: str | None = None
                    checks: list[dict[str, Any]] = []
                    train_dataset_id: str | None = None
                    test_dataset_id: str | None = None

                    if alpha_id:
                        details = self._fetch_alpha_details(
                            client_ctx,
                            alpha_id,
                            deadline=deadline,
                            operation_key=request.operation_key,
                        )
                        if details is not None:
                            metrics = details.get("metrics", {})
                            metric_sets = details.get("metric_sets", {})
                            quality_grade = details.get("quality_grade")
                            checks = details.get("checks", [])
                            train_dataset_id = _optional_text(
                                details.get("train_dataset_id")
                                or details.get("trainDatasetId")
                            )
                            test_dataset_id = _optional_text(
                                details.get("test_dataset_id")
                                or details.get("testDatasetId")
                            )

                    if not train_dataset_id and (alpha_id or sim_id):
                        train_dataset_id = f"wqb-is-{alpha_id or sim_id}"
                    if not test_dataset_id and (alpha_id or sim_id):
                        test_dataset_id = f"wqb-os-{alpha_id or sim_id}"

                    if not metrics:
                        metrics = _finite_metrics(
                            poll_data.get("metrics") or poll_data.get("is")
                        )
                        metric_sets = _metric_sets(
                            poll_data.get("metric_sets") or poll_data
                        )

                    evidence = self._evidence(
                        {
                            "operation": "simulate",
                            "request_key": request.operation_key,
                            "simulation_id": sim_id,
                            "alpha_id": alpha_id,
                            "response": poll_data,
                        }
                    )

                    simulation_res = SimulationResult(
                        operation_key=request.operation_key,
                        candidate_id=request.candidate_id,
                        status=ExternalOperationStatus.SUCCEEDED,
                        execution_mode=ExecutionMode.REAL,
                        external_id=sim_id or alpha_id,
                        alpha_id=alpha_id,
                        expression=request.expression,
                        settings=request.settings,
                        metrics=metrics,
                        metric_sets=metric_sets,
                        metrics_source="worldquant_api",
                        provenance=EvidenceProvenance.AUTHORITATIVE,
                        fitness_mode=FitnessMode.EMPIRICAL,
                        train_dataset_id=train_dataset_id,
                        test_dataset_id=test_dataset_id,
                        quality_grade=quality_grade,
                        checks=checks,
                        evidence_refs=evidence,
                        observed_at=datetime.now(timezone.utc),
                    )
                    if self.simulation_store is not None:
                        self.simulation_store.complete_simulation(simulation_res)

                    if ast_fp:
                        self.simulation_cache.put(ast_fp, set_hash, simulation_res)

                    return simulation_res

                if status in {"ERROR", "FAILED", "CANCELLED"}:
                    reason = (
                        poll_data.get("message") or poll_data.get("error") or status
                    )
                    evidence = self._evidence(
                        {
                            "operation": "simulate",
                            "request_key": request.operation_key,
                            "simulation_id": sim_id,
                            "status": status,
                            "reason": str(reason),
                        }
                    )
                    failed_res = SimulationResult(
                        operation_key=request.operation_key,
                        candidate_id=request.candidate_id,
                        status=ExternalOperationStatus.FAILED,
                        execution_mode=ExecutionMode.REAL,
                        external_id=sim_id,
                        expression=request.expression,
                        settings=request.settings,
                        error_code=f"SIMULATION_{status}: {reason}",
                        evidence_refs=evidence,
                        observed_at=datetime.now(timezone.utc),
                    )
                    if self.simulation_store is not None:
                        self.simulation_store.complete_simulation(failed_res)
                    return failed_res

                self._sleep_with_deadline(
                    current_interval,
                    deadline=deadline,
                    operation_key=request.operation_key,
                )
                current_interval = min(max_interval, current_interval * backoff_factor)

        except BrowserOperationTimeoutError:
            unknown_res = SimulationResult(
                operation_key=request.operation_key,
                candidate_id=request.candidate_id,
                status=ExternalOperationStatus.UNKNOWN_EXTERNAL_RESULT,
                execution_mode=ExecutionMode.UNKNOWN_EXTERNAL_RESULT,
                external_id=sim_id,
                expression=request.expression,
                settings=request.settings,
                error_code="SIMULATION_TIMEOUT",
                evidence_refs=self._evidence(
                    {
                        "operation": "simulate",
                        "request_key": request.operation_key,
                        "simulation_id": sim_id,
                        "reason": "external poll deadline exceeded",
                    }
                ),
                observed_at=datetime.now(timezone.utc),
            )
            if self.simulation_store is not None:
                self.simulation_store.complete_simulation(unknown_res)
            raise
        except BrowserAuthenticationRequiredError:
            raise
        except BrowserContractError as exc:
            if self._is_run_lease_loss(exc):
                raise
            failed_res = SimulationResult(
                operation_key=request.operation_key,
                candidate_id=request.candidate_id,
                status=ExternalOperationStatus.FAILED,
                execution_mode=ExecutionMode.REAL,
                external_id=sim_id,
                expression=request.expression,
                settings=request.settings,
                error_code=f"SIMULATION_FAILED: {exc}",
                evidence_refs=self._evidence(
                    {
                        "operation": "simulate",
                        "request_key": request.operation_key,
                        "simulation_id": sim_id,
                        "reason": str(exc),
                    }
                ),
                observed_at=datetime.now(timezone.utc),
            )
            if self.simulation_store is not None:
                self.simulation_store.complete_simulation(failed_res)
            return failed_res
        finally:
            if self._http_client is None:
                client_ctx.close()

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
        if not requests_or_candidates:
            return []

        # 1. Normalize input items into SimulationRequest objects
        requests: list[SimulationRequest] = []
        for item in requests_or_candidates:
            if isinstance(item, SimulationRequest):
                requests.append(item)
            elif isinstance(item, AlphaCandidate):
                sim_settings = (
                    settings
                    or getattr(self.settings, "simulation_settings", None)
                    or dict(DEFAULT_SIMULATION_SETTINGS)
                )
                req = SimulationRequest(
                    operation_key=f"sim-batch-{item.candidate_id}",
                    candidate_id=item.candidate_id,
                    expression=item.expression,
                    settings=sim_settings,
                )
                requests.append(req)
            else:
                requests.append(item)

        results: list[SimulationResult | None] = [None] * len(requests)
        requests_to_execute: list[tuple[int, SimulationRequest]] = []

        # Capture trace context for worker threads and cache spans to inherit parent span
        active_trace_ctx = get_active_trace_context()

        # 2. Check SimulationCache BEFORE claiming concurrency slots (Idempotency)
        for idx, req in enumerate(requests):
            ast_fp = compute_ast_fingerprint(req.expression)
            set_hash = compute_settings_hash(req.settings, app_settings=self.settings)
            cached_res: SimulationResult | None = None
            if ast_fp:
                cached_res = self.simulation_cache.get(
                    ast_fp, set_hash, max_age_days=30.0
                )
            if (
                cached_res is not None
                and cached_res.status == ExternalOperationStatus.SUCCEEDED
            ):
                logger.info(
                    "Simulation cache hit for AST fingerprint %s (candidate %s)",
                    ast_fp[:12],
                    req.candidate_id,
                )
                evidence = [
                    f"cache://ast_fingerprint/{ast_fp}",
                    *cached_res.evidence_refs,
                ]
                reused_res = cached_res.model_copy(
                    update={
                        "operation_key": req.operation_key,
                        "candidate_id": req.candidate_id,
                        "expression": req.expression or cached_res.expression,
                        "settings": req.settings or cached_res.settings,
                        "evidence_refs": evidence,
                        "observed_at": datetime.now(timezone.utc),
                    }
                )
                if self.simulation_store is not None:
                    self.simulation_store.complete_simulation(reused_res)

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
                        "ast_fingerprint": ast_fp,
                    },
                    trace_context=active_trace_ctx,
                ) as cache_span_obs:
                    if cache_span_obs is not None and hasattr(cache_span_obs, "update"):
                        try:
                            cache_meta: dict[str, Any] = {}
                            if reused_res.alpha_id:
                                cache_meta["alpha_id"] = reused_res.alpha_id
                                cache_meta["platform_url"] = (
                                    f"https://platform.worldquantbrain.com/alphas/{reused_res.alpha_id}"
                                )
                            cache_span_obs.update(
                                output={
                                    "status": (
                                        reused_res.status.value
                                        if hasattr(reused_res.status, "value")
                                        else str(reused_res.status)
                                    ),
                                    "alpha_id": reused_res.alpha_id,
                                    "metrics": reused_res.metrics,
                                    "error_code": reused_res.error_code,
                                    "checks": reused_res.checks or [],
                                    "cache_hit": True,
                                },
                                metadata=cache_meta or None,
                            )
                        except Exception:
                            logger.debug(
                                "Suppressed exception in simulate_batch()",
                                exc_info=True,
                            )
                            pass

                results[idx] = reused_res
            else:
                requests_to_execute.append((idx, req))

        # If all candidates had cache hits, return immediately without network calls
        if not requests_to_execute:
            return [r for r in results if r is not None]

        # 3. Determine concurrency
        concurrency = self._worker_pool_concurrency(max_concurrency, max_workers)
        concurrency = max(1, min(concurrency, len(requests_to_execute)))

        # 4. Worker simulation with error isolation, staggered initiation, and 429 backoff
        poll_interval = getattr(
            self.settings, "wqb_simulation_poll_interval_seconds", 1.0
        )
        initial_backoff = (
            0.05
            if (
                "PYTEST_CURRENT_TEST" in os.environ
                or (poll_interval is not None and poll_interval < 0.1)
            )
            else 30.0
        )
        rate_limiter = _PoolRateLimiter(initial_backoff=initial_backoff)

        # Stagger delay base (e.g. 1.5s * worker_idx to prevent hitting WorldQuant API at the same millisecond)
        stagger_step = getattr(
            self.settings, "wqb_simulation_stagger_delay_seconds", 1.5
        )
        if poll_interval is not None and poll_interval < 0.1:
            stagger_step = min(stagger_step, poll_interval)

        def _worker_simulate(
            req: SimulationRequest, worker_idx: int = 0
        ) -> SimulationResult:
            if worker_idx > 0 and stagger_step > 0:
                time.sleep(stagger_step * worker_idx)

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
                trace_context=active_trace_ctx,
            ) as span_obs:

                def _record_span_result(
                    result_obj: SimulationResult,
                ) -> SimulationResult:
                    if span_obs is not None and hasattr(span_obs, "update"):
                        try:
                            sim_meta: dict[str, Any] = {}
                            if result_obj.alpha_id:
                                sim_meta["alpha_id"] = result_obj.alpha_id
                                sim_meta["platform_url"] = (
                                    f"https://platform.worldquantbrain.com/alphas/{result_obj.alpha_id}"
                                )
                            span_obs.update(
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
                            logger.debug(
                                "Suppressed exception in _record_span_result()",
                                exc_info=True,
                            )
                            pass
                    return result_obj

                timeout_budget = (
                    getattr(self.settings, "wqb_simulation_poll_timeout_seconds", 300.0)
                    or 300.0
                )
                worker_deadline = time.monotonic() + timeout_budget

                max_rate_retries = 3
                for attempt in range(max_rate_retries + 1):
                    if time.monotonic() >= worker_deadline:
                        logger.warning(
                            "Simulation total timeout budget (%.0fs) exceeded for candidate %s",
                            timeout_budget,
                            req.candidate_id,
                        )
                        return _record_span_result(
                            SimulationResult(
                                operation_key=req.operation_key,
                                candidate_id=req.candidate_id,
                                status=ExternalOperationStatus.UNKNOWN_EXTERNAL_RESULT,
                                execution_mode=ExecutionMode.UNKNOWN_EXTERNAL_RESULT,
                                expression=req.expression,
                                settings=req.settings,
                                error_code="BROWSER_TIMEOUT",
                                evidence_refs=[f"error://timeout/{req.operation_key}"],
                                observed_at=datetime.now(timezone.utc),
                            )
                        )

                    rate_limiter.wait_if_paused()
                    self.emergency_stop.assert_clear()
                    self.pause_control.assert_clear()

                    try:
                        res = self.simulate(req)
                        rate_limiter.reset()
                        return _record_span_result(res)
                    except QuotaExceededError as exc:
                        msg = str(exc).lower()
                        if "rate limit" in msg or "429" in msg:
                            if attempt < max_rate_retries:
                                wait_time = rate_limiter.trigger_rate_limit()
                                if time.monotonic() + wait_time >= worker_deadline:
                                    logger.warning(
                                        "Simulation deadline will expire during 429 wait (%.1fs) for %s",
                                        wait_time,
                                        req.candidate_id,
                                    )
                                    return _record_span_result(
                                        SimulationResult(
                                            operation_key=req.operation_key,
                                            candidate_id=req.candidate_id,
                                            status=ExternalOperationStatus.UNKNOWN_EXTERNAL_RESULT,
                                            execution_mode=ExecutionMode.UNKNOWN_EXTERNAL_RESULT,
                                            expression=req.expression,
                                            settings=req.settings,
                                            error_code="BROWSER_TIMEOUT",
                                            evidence_refs=[
                                                f"error://timeout/{req.operation_key}"
                                            ],
                                            observed_at=datetime.now(timezone.utc),
                                        )
                                    )
                                logger.warning(
                                    "Worker hit rate limit (429) on %s. Pausing pool for %.1fs (retry attempt %d/%d)...",
                                    req.candidate_id,
                                    wait_time,
                                    attempt + 1,
                                    max_rate_retries,
                                )
                                time.sleep(wait_time)
                                continue
                            logger.error(
                                "Rate limit (429) retries exhausted for %s after %d attempts: %s",
                                req.candidate_id,
                                max_rate_retries,
                                exc,
                            )
                            return _record_span_result(
                                SimulationResult(
                                    operation_key=req.operation_key,
                                    candidate_id=req.candidate_id,
                                    status=ExternalOperationStatus.FAILED,
                                    execution_mode=ExecutionMode.REAL,
                                    expression=req.expression,
                                    settings=req.settings,
                                    error_code=f"RATE_LIMITED: {exc}",
                                    observed_at=datetime.now(timezone.utc),
                                )
                            )
                        # Daily quota exhausted, cannot retry
                        raise
                    except BrowserOperationTimeoutError as exc:
                        logger.warning(
                            "Simulation timed out for candidate %s: %s",
                            req.candidate_id,
                            exc,
                        )
                        return _record_span_result(
                            SimulationResult(
                                operation_key=req.operation_key,
                                candidate_id=req.candidate_id,
                                status=ExternalOperationStatus.UNKNOWN_EXTERNAL_RESULT,
                                execution_mode=ExecutionMode.UNKNOWN_EXTERNAL_RESULT,
                                expression=req.expression,
                                settings=req.settings,
                                error_code="BROWSER_TIMEOUT",
                                evidence_refs=[f"error://timeout/{req.operation_key}"],
                                observed_at=datetime.now(timezone.utc),
                            )
                        )
                    except BrowserContractError as exc:
                        if self._is_run_lease_loss(exc):
                            raise
                        logger.warning(
                            "Browser contract error for candidate %s: %s",
                            req.candidate_id,
                            exc,
                        )
                        return _record_span_result(
                            SimulationResult(
                                operation_key=req.operation_key,
                                candidate_id=req.candidate_id,
                                status=ExternalOperationStatus.FAILED,
                                execution_mode=ExecutionMode.REAL,
                                expression=req.expression,
                                settings=req.settings,
                                error_code=f"SIMULATION_FAILED: {exc}",
                                evidence_refs=[f"error://contract/{req.operation_key}"],
                                observed_at=datetime.now(timezone.utc),
                            )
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
                            "Unexpected error simulating %s: %s", req.candidate_id, exc
                        )
                        return _record_span_result(
                            SimulationResult(
                                operation_key=req.operation_key,
                                candidate_id=req.candidate_id,
                                status=ExternalOperationStatus.FAILED,
                                execution_mode=ExecutionMode.REAL,
                                expression=req.expression,
                                settings=req.settings,
                                error_code=f"SIMULATION_FAILED: {exc}",
                                observed_at=datetime.now(timezone.utc),
                            )
                        )
                return _record_span_result(
                    SimulationResult(
                        operation_key=req.operation_key,
                        candidate_id=req.candidate_id,
                        status=ExternalOperationStatus.FAILED,
                        execution_mode=ExecutionMode.REAL,
                        expression=req.expression,
                        settings=req.settings,
                        error_code="SIMULATION_FAILED: retries exhausted",
                        observed_at=datetime.now(timezone.utc),
                    )
                )

        if len(requests_to_execute) == 1 or concurrency == 1:
            for submit_idx, (idx, req) in enumerate(requests_to_execute):
                results[idx] = _worker_simulate(req, worker_idx=submit_idx)
        else:
            first_session_exception: Exception | None = None
            with ThreadPoolExecutor(max_workers=concurrency) as executor:
                parent_context = copy_context()
                future_to_idx = {
                    executor.submit(
                        parent_context.copy().run,
                        _worker_simulate,
                        req,
                        submit_idx,
                    ): idx
                    for submit_idx, (idx, req) in enumerate(requests_to_execute)
                }
                for future in as_completed(future_to_idx):
                    idx = future_to_idx[future]
                    try:
                        results[idx] = future.result()
                    except (
                        BrowserAuthenticationRequiredError,
                        EmergencyStopError,
                        RunPausedError,
                        QuotaExceededError,
                    ) as exc:
                        if first_session_exception is None:
                            first_session_exception = exc
            if first_session_exception is not None:
                raise first_session_exception

        return [r for r in results if r is not None]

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
        if not request.alpha_id:
            raise BrowserContractError("submission requires a reconciled alpha id")
        self._before_external("submission", self.settings.wqb_daily_submission_limit)

        client_ctx = self._client()
        try:
            # Step 0: Pre-check submission checks via GET /alphas/{alpha_id}/check
            if getattr(self.settings, "wqb_check_submission_before_submit", True):
                check_data = self.check_submission(
                    request.alpha_id,
                    client=client_ctx,
                    poll_pending=True,
                    timeout=getattr(self, "submit_delay_seconds", 30.0),
                )
            else:
                check_data = {}

            is_checks = (check_data.get("is", {}) or {}).get("checks", [])
            if not isinstance(is_checks, list):
                is_checks = check_data.get("checks", [])
            if not isinstance(is_checks, list):
                is_checks = []

            failed_checks = [
                c
                for c in is_checks
                if isinstance(c, dict)
                and (
                    c.get("result") in ("FAIL", "FAILED")
                    or c.get("status") in ("FAIL", "FAILED")
                )
            ]
            pending_checks = [
                c
                for c in is_checks
                if isinstance(c, dict)
                and (c.get("result") == "PENDING" or c.get("status") == "PENDING")
            ]

            if failed_checks or pending_checks:
                failed_names = [c.get("name", "UNKNOWN") for c in failed_checks]
                pending_names = [c.get("name", "UNKNOWN") for c in pending_checks]
                logger.warning(
                    "Submission pre-check failed for alpha %s: failed=%s, pending=%s. Aborting submit request to prevent 403.",
                    request.alpha_id,
                    failed_names,
                    pending_names,
                )

                # Ingest correlation feedback if self-correlation or similar check failed
                if hasattr(check_data, "get"):
                    try:
                        feedback = CorrelationFeedbackParser.parse_submit_response(
                            alpha_id=request.alpha_id,
                            status_code=200,
                            response_json=check_data,
                            expression=request.expression or "",
                            candidate_id=request.candidate_id,
                        )
                        if feedback:
                            self._ingest_correlation_feedback(feedback, request)
                    except Exception as fb_exc:
                        logger.debug("Failed parsing pre-check feedback: %s", fb_exc)

                reconciled_details = self._fetch_alpha_details(
                    client_ctx, request.alpha_id
                )
                date_submitted = (reconciled_details or {}).get("dateSubmitted")
                alpha_status = (reconciled_details or {}).get("status")
                alpha_stage = (reconciled_details or {}).get("stage", "IS")

                check_reasons = [f"CHECK_FAIL:{name}" for name in failed_names]
                if pending_names:
                    check_reasons.extend(
                        [f"CHECK_PENDING:{name}" for name in pending_names]
                    )

                evidence = self._evidence(
                    {
                        "operation": "submit_precheck",
                        "request_key": request.operation_key,
                        "alpha_id": request.alpha_id,
                        "check_status": "FAILED",
                        "failed_checks": failed_names,
                        "pending_checks": pending_names,
                        "date_submitted": date_submitted,
                        "alpha_status": alpha_status,
                        "alpha_stage": alpha_stage,
                    }
                )
                evidence.extend(check_reasons)

                is_metrics = (
                    (reconciled_details or {}).get("metrics")
                    or (reconciled_details or {}).get("is")
                    or {}
                )
                sharpe_val = is_metrics.get("sharpe")
                fitness_val = is_metrics.get("fitness")
                turnover_val = is_metrics.get("turnover")
                returns_val = is_metrics.get("returns")

                record = SubmissionRecord(
                    operation_key=request.operation_key,
                    candidate_id=request.candidate_id,
                    candidate_fingerprint=request.candidate_fingerprint,
                    request_hash=request_hash(request),
                    status=SubmissionStatus.FAILED,
                    external_id=request.alpha_id,
                    evidence_refs=evidence,
                    alpha_id=request.alpha_id,
                    stage=alpha_stage or "IS",
                    date_submitted=date_submitted,
                    sharpe=float(sharpe_val) if sharpe_val is not None else None,
                    fitness=float(fitness_val) if fitness_val is not None else None,
                    turnover=float(turnover_val) if turnover_val is not None else None,
                    returns=float(returns_val) if returns_val is not None else None,
                    expression=request.expression,
                )
                if self.submission_store is not None:
                    try:
                        self.submission_store.update(
                            request.operation_key,
                            status=record.status,
                            external_id=record.external_id,
                            evidence_refs=record.evidence_refs,
                            alpha_id=record.alpha_id,
                            stage=record.stage,
                            date_submitted=record.date_submitted,
                            sharpe=record.sharpe,
                            fitness=record.fitness,
                            turnover=record.turnover,
                            returns=record.returns,
                        )
                    except Exception as store_exc:
                        logger.warning(
                            "Failed updating submission store: %s", store_exc
                        )
                return record

            if is_checks:
                logger.info(
                    "Alpha %s passed all %d platform submission checks. Proceeding to submit...",
                    request.alpha_id,
                    len(is_checks),
                )

            # Step 1: Initial submit request POST /alphas/{alpha_id}/submit
            try:
                resp1 = self._api_post(
                    client_ctx, f"/alphas/{request.alpha_id}/submit", {}
                )
            except BrowserAuthenticationRequiredError:
                if (
                    self.settings.wqb_email
                    and self.settings.wqb_password
                    and self.settings.wqb_email.get_secret_value().strip()
                    and self.settings.wqb_password.get_secret_value().strip()
                ):
                    self.auth_session.get_cookie_header(
                        force_refresh=True, client=client_ctx
                    )
                    resp1 = self._api_post(
                        client_ctx, f"/alphas/{request.alpha_id}/submit", {}
                    )
                else:
                    raise
            if resp1.status_code in {400, 403, 422}:
                logger.warning(
                    "Step 1 submit rejected with HTTP %s for alpha %s",
                    resp1.status_code,
                    request.alpha_id,
                )
                if hasattr(resp1, "text") and (
                    "selfCorrelated" in resp1.text or resp1.status_code == 403
                ):
                    try:
                        resp1_json = (
                            resp1.json()
                            if callable(getattr(resp1, "json", None))
                            else {}
                        )
                        if isinstance(resp1_json, dict):
                            feedback = CorrelationFeedbackParser.parse_submit_response(
                                alpha_id=request.alpha_id,
                                status_code=resp1.status_code,
                                response_json=resp1_json,
                                expression=request.expression or "",
                                candidate_id=request.candidate_id,
                            )
                            self._ingest_correlation_feedback(feedback, request)
                    except Exception:
                        logger.debug("Suppressed exception in _submit()", exc_info=True)
                        pass
                resp = resp1
                reconciled_details = self._fetch_alpha_details(
                    client_ctx, request.alpha_id
                )
                date_submitted = (reconciled_details or {}).get("dateSubmitted")
                alpha_status = (reconciled_details or {}).get("status")
                alpha_stage = (reconciled_details or {}).get("stage")
                is_truly_submitted = False
                status = SubmissionStatus.FAILED
            else:
                logger.info(
                    "Step 1 submit returned HTTP %s (queued correlation check) for alpha %s. Waiting %ss for Step 2 OS transfer confirmation...",
                    resp1.status_code,
                    request.alpha_id,
                    getattr(self, "submit_delay_seconds", 30.0),
                )

                # Server computes SELF_CORRELATION (wait 30s)
                delay = getattr(self, "submit_delay_seconds", 30.0)
                if delay > 0:
                    time.sleep(delay)

                # Re-open / refresh auth client context before POST step 2 if not using static http_client
                if self._http_client is None:
                    client_ctx.close()
                    client_ctx = self._client()

                # Step 2: Second submit POST to confirm transfer to OS
                try:
                    resp2 = self._api_post(
                        client_ctx, f"/alphas/{request.alpha_id}/submit", {}
                    )
                except BrowserAuthenticationRequiredError:
                    if (
                        self.settings.wqb_email
                        and self.settings.wqb_password
                        and self.settings.wqb_email.get_secret_value().strip()
                        and self.settings.wqb_password.get_secret_value().strip()
                    ):
                        self.auth_session.get_cookie_header(
                            force_refresh=True, client=client_ctx
                        )
                        resp2 = self._api_post(
                            client_ctx, f"/alphas/{request.alpha_id}/submit", {}
                        )
                    else:
                        raise

                resp = resp2
                is_http_ok = resp.status_code in {200, 201, 204}

                # Reconcile state via GET /alphas/{alpha_id}
                reconciled_details = self._fetch_alpha_details(
                    client_ctx, request.alpha_id
                )
                date_submitted = (reconciled_details or {}).get("dateSubmitted")
                alpha_status = (reconciled_details or {}).get("status")
                alpha_stage = (reconciled_details or {}).get("stage")

                is_truly_submitted = (
                    date_submitted is not None
                    or alpha_status == "ACTIVE"
                    or alpha_stage == "OS"
                ) and alpha_stage != "IS"

                if is_truly_submitted:
                    status = SubmissionStatus.SUCCEEDED
                elif resp.status_code in {400, 403, 422} or (
                    is_http_ok and not is_truly_submitted
                ):
                    status = SubmissionStatus.FAILED
                    logger.warning(
                        "Step 2 submission rejected for alpha %s: Step 1 returned HTTP %s (queued correlation check), but Step 2 returned HTTP %s (stage=%s, status=%s)",
                        request.alpha_id,
                        resp1.status_code,
                        resp.status_code,
                        alpha_stage,
                        alpha_status,
                    )
                else:
                    status = SubmissionStatus.UNKNOWN_EXTERNAL_RESULT

                # Parse self-correlation feedback if present in Step 2 response
                if hasattr(resp, "text") and (
                    "selfCorrelated" in resp.text or resp.status_code == 403
                ):
                    try:
                        resp_json = (
                            resp.json() if callable(getattr(resp, "json", None)) else {}
                        )
                        if isinstance(resp_json, dict):
                            feedback = CorrelationFeedbackParser.parse_submit_response(
                                alpha_id=request.alpha_id,
                                status_code=resp.status_code,
                                response_json=resp_json,
                                expression=request.expression or "",
                                candidate_id=request.candidate_id,
                            )
                            self._ingest_correlation_feedback(feedback, request)
                    except Exception:
                        logger.debug("Suppressed exception in _submit()", exc_info=True)
                        pass

            is_metrics = (
                (reconciled_details or {}).get("metrics")
                or (reconciled_details or {}).get("is")
                or {}
            )
            sharpe_val = is_metrics.get("sharpe")
            fitness_val = is_metrics.get("fitness")
            turnover_val = is_metrics.get("turnover")
            returns_val = is_metrics.get("returns")

            evidence = self._evidence(
                {
                    "operation": "submit",
                    "request_key": request.operation_key,
                    "alpha_id": request.alpha_id,
                    "status_code": resp.status_code,
                    "date_submitted": date_submitted,
                    "alpha_status": alpha_status,
                    "alpha_stage": alpha_stage,
                    "body_snippet": resp.text[:500] if hasattr(resp, "text") else None,
                }
            )

            record = SubmissionRecord(
                operation_key=request.operation_key,
                candidate_id=request.candidate_id,
                candidate_fingerprint=request.candidate_fingerprint,
                request_hash=request_hash(request),
                status=status,
                external_id=request.alpha_id,
                evidence_refs=evidence,
                alpha_id=request.alpha_id,
                stage=alpha_stage or ("OS" if is_truly_submitted else "IS"),
                date_submitted=date_submitted,
                sharpe=float(sharpe_val) if sharpe_val is not None else None,
                fitness=float(fitness_val) if fitness_val is not None else None,
                turnover=float(turnover_val) if turnover_val is not None else None,
                returns=float(returns_val) if returns_val is not None else None,
                expression=request.expression,
            )

            if self.submission_store is not None:
                try:
                    self.submission_store.update(
                        request.operation_key,
                        status=status,
                        external_id=request.alpha_id,
                        evidence_refs=evidence,
                        alpha_id=request.alpha_id,
                        stage=record.stage,
                        date_submitted=record.date_submitted,
                        sharpe=record.sharpe,
                        fitness=record.fitness,
                        turnover=record.turnover,
                        returns=record.returns,
                        expression=record.expression,
                    )
                except Exception as store_exc:
                    logger.warning("Failed to update submission store: %s", store_exc)

            return record
        finally:
            if self._http_client is None:
                client_ctx.close()
