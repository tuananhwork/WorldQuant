"""Adapter transport: _BrainDirectApiAdapterTransport."""

from __future__ import annotations

import logging
import os
import re
import time
from collections.abc import Callable
from typing import Any

import httpx

from brain_research.adapters.direct_api.adapter_base import _BrainDirectApiAdapterBase
from brain_research.adapters.direct_api.adapter_support import (
    _MAX_SLOT_RETRIES,
    _normalize_alpha_details,
    _PostRetryState,
)
from brain_research.application.contracts import (
    BrowserAuthenticationRequiredError,
    BrowserContractError,
    BrowserOperationTimeoutError,
)
from brain_research.domain.models_execution import SubmissionRequest
from brain_research.persistence.runtime import (
    QuotaExceededError,
)

logger = logging.getLogger(__name__)


class _BrainDirectApiAdapterTransport(_BrainDirectApiAdapterBase):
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

            # [INVARIANT:ASYNC_RECORDSET] Lazily computed resources (checks, recordsets)
            # answer 200 with an empty body and Retry-After until the data is ready.
            if (
                resp.status_code == 200
                and not resp.content.strip()
                and "Retry-After" in resp.headers
                and attempt < max_retries - 1
            ):
                self._sleep_with_deadline(
                    self._retry_after_seconds(resp, default=1.0),
                    deadline=deadline,
                    operation_key=operation_key,
                )
                continue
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
