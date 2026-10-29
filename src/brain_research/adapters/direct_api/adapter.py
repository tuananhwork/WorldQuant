"""Direct HTTP API adapter for WorldQuant BRAIN simulation and catalog access."""

from __future__ import annotations

import json
import logging
import os
import time
from collections.abc import Sequence
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx

from brain_research.adapters.direct_api.adapter_batch import _BatchSimulation
from brain_research.adapters.direct_api.adapter_simulation import _SimulationRun
from brain_research.adapters.direct_api.adapter_submission import (
    _OsPnlSync,
    _SubmitRun,
)
from brain_research.adapters.direct_api.adapter_support import shared_simulation_gate
from brain_research.adapters.direct_api.adapter_transport import (
    _BrainDirectApiAdapterTransport,
)
from brain_research.adapters.direct_api.catalog import (
    _is_rich_catalog,
    _normalize_catalog_snapshot_payload,
)
from brain_research.application.contracts import (
    BrowserAuthenticationRequiredError,
    BrowserContractError,
    BrowserOperationTimeoutError,
)
from brain_research.domain.alpha_default_catalog import BrainCatalog
from brain_research.domain.catalog_field_table import BRAIN_FIELDS_CATALOG
from brain_research.domain.correlation_proxy import LocalCorrelationProxy
from brain_research.domain.models import AlphaCandidate
from brain_research.domain.models_execution import (
    SimulationRequest,
    SimulationResult,
    SubmissionRecord,
    SubmissionRequest,
)
from brain_research.domain.operator_enrichment import enrich_catalog_operator
from brain_research.persistence.os_pnl import load_os_daily_pnl_from_db
from brain_research.persistence.runtime import (
    QuotaExceededError,
)

logger = logging.getLogger(__name__)
_BASELINE_FIELDS = {f["name"]: f for f in BRAIN_FIELDS_CATALOG}
# GET /alphas/{id}/check is asynchronous; poll within a bounded budget (~ polls * wait).
_CHECK_MAX_POLLS = 10
_CHECK_MAX_WAIT_SECONDS = 5.0


def _retry_after_seconds(response: httpx.Response) -> float:
    """Server-suggested delay before polling again, clamped to the polling budget."""
    try:
        suggested = float(response.headers.get("Retry-After", "1"))
    except ValueError:
        suggested = 1.0
    return min(max(suggested, 0.0), _CHECK_MAX_WAIT_SECONDS)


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


class BrainDirectApiAdapter(_BrainDirectApiAdapterTransport):
    """Direct HTTP API adapter communicating with https://api.worldquantbrain.com."""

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
                except QuotaExceededError:
                    logger.warning(
                        "OS alpha list rate limited (page %d); continuing with %d records",
                        page,
                        len(submitted),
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
        url = f"{self.settings.wqb_api_base_url.rstrip('/')}/alphas/{alpha_id}/check"
        try:
            checks: dict[str, dict[str, Any]] = {}
            for poll in range(_CHECK_MAX_POLLS):
                self._rate_pacer.acquire()
                resp = self._send(client_ctx, "GET", url, timeout=10.0)
                if resp.status_code in {401, 403}:
                    resp = self._renew_session_and_resend(
                        client_ctx,
                        resp,
                        lambda: self._send(client_ctx, "GET", url, timeout=10.0),
                    )
                if resp.status_code != 200:
                    logger.warning(
                        "GET /check for alpha %s returned HTTP %s",
                        alpha_id,
                        resp.status_code,
                    )
                    return {}
                # [INVARIANT:ASYNC_CHECK] The platform computes checks lazily: an empty
                # body (with Retry-After) or a PENDING self-correlation means "ask again".
                if resp.content.strip():
                    is_checks = resp.json().get("is", {}).get("checks", [])
                    checks = {
                        str(c.get("name", "")): c
                        for c in is_checks
                        if isinstance(c, dict) and c.get("name")
                    }
                    pending = (
                        checks.get("SELF_CORRELATION", {}).get("result") == "PENDING"
                    )
                    if checks and not pending:
                        return checks
                if poll < _CHECK_MAX_POLLS - 1:
                    time.sleep(_retry_after_seconds(resp))
            logger.warning(
                "Platform checks for alpha %s still pending after %d polls",
                alpha_id,
                _CHECK_MAX_POLLS,
            )
            return checks
        except Exception as exc:
            logger.warning("Failed fetching /check for alpha %s: %s", alpha_id, exc)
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
        proxy = self._os_correlation_proxy()

        # If candidate_pnl is an alpha_id string, fetch its daily-pnl series
        actual_pnl: dict[str, float] | list[float]
        exclude: str | None = None
        if isinstance(candidate_pnl, str):
            exclude = candidate_pnl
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
            exclude_alpha_id=exclude,
        )

    def local_self_correlation(self, alpha_id: str) -> tuple[float, str | None] | None:
        """Max daily-PnL correlation of ``alpha_id`` with the stored submitted alphas.

        Mirrors the platform's SELF_CORRELATION (trailing four-year window) so a value is
        available while ``/check`` is still pending. None when either side has no data.
        """
        proxy = self._os_correlation_proxy()
        if not proxy.os_daily_pnl and not proxy.os_pnl:
            return None
        candidate_pnl = self.fetch_alpha_daily_pnl(alpha_id)
        if not candidate_pnl:
            return None
        _, max_corr, correlated_id = proxy.check_candidate_correlation(
            candidate_pnl, threshold=1.0, exclude_alpha_id=alpha_id
        )
        return max_corr, correlated_id

    def daily_pnl_ready(self, alpha_id: str) -> bool:
        """Whether the platform has published the alpha's daily PnL recordset yet."""
        return bool(self.fetch_alpha_daily_pnl(alpha_id))

    def _os_correlation_proxy(self) -> LocalCorrelationProxy:
        """Proxy loaded with stored OS daily PnL, else with known submitted records."""
        proxy = LocalCorrelationProxy()
        db_engine = (
            getattr(self, "engine", None)
            or getattr(self.simulation_store, "engine", None)
            or getattr(self.simulation_store, "_engine", None)
            or getattr(self, "_correlation_engine", None)
        )
        if db_engine is None and getattr(self, "settings", None):
            try:
                from brain_research.persistence.runtime_support import (
                    create_runtime_engine,
                )

                db_engine = create_runtime_engine(self.settings)
                self._correlation_engine = db_engine
            except Exception:
                logger.debug(
                    "Suppressed exception creating the correlation engine",
                    exc_info=True,
                )
        if db_engine is not None:
            load_os_daily_pnl_from_db(proxy, db_engine)
        if not proxy.os_daily_pnl and not proxy.os_pnl:
            proxy.load_os_pnl_from_records(self.get_known_submitted_alphas())
        return proxy

    def simulate(self, request: SimulationRequest) -> SimulationResult:
        gate = shared_simulation_gate(
            getattr(self.settings, "wqb_platform_concurrent_simulations", 2)
        )
        with gate.slot(
            hold_on=(BrowserOperationTimeoutError,),
            hold_seconds=float(
                getattr(self.settings, "wqb_timeout_slot_hold_seconds", 300.0)
            ),
        ):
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
