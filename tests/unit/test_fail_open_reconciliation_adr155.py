"""Unit tests for ADR-155: Fail-open reconciliation rate limits and DB-first OS sync."""

from __future__ import annotations

import time
from unittest.mock import MagicMock

import httpx
import pytest

from brain_research.adapters.direct_api import BrainDirectApiAdapter
from brain_research.config import Settings
from brain_research.persistence.runtime import QuotaExceededError

# Save unpatched reference at import time before conftest autouse fixture stubs it
_REAL_SYNC_OS_DAILY_PNL = BrainDirectApiAdapter.sync_os_daily_pnl


def test_api_get_fail_open_on_429():
    """Verify that _api_get with retry_on_rate_limit=False fails open immediately without sleeping."""

    def rate_limit_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            429,
            headers={"Retry-After": "55"},
            json={"message": "Rate limit exceeded"},
        )

    client = httpx.Client(transport=httpx.MockTransport(rate_limit_handler))
    adapter = BrainDirectApiAdapter(
        Settings(wqb_cookie_string="mock_cookie=1"), http_client=client
    )

    start = time.monotonic()
    with pytest.raises(QuotaExceededError) as exc_info:
        adapter._api_get(
            client,
            "/users/self/alphas?stage=OS&limit=50&offset=0",
            retry_on_rate_limit=False,
        )
    elapsed = time.monotonic() - start

    # Must fail open immediately (< 0.5s), NOT sleep for 55.0 seconds
    assert elapsed < 0.5, f"Took too long ({elapsed:.2f}s); likely slept on 429"
    assert "Rate limit exceeded" in str(exc_info.value)


def test_fetch_submitted_alphas_fails_open_on_429():
    """Verify that fetch_submitted_alphas fails open on 429, returning empty list without retry or crash."""

    def rate_limit_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            429,
            headers={"Retry-After": "55"},
            json={"message": "Rate limit exceeded"},
        )

    client = httpx.Client(transport=httpx.MockTransport(rate_limit_handler))
    adapter = BrainDirectApiAdapter(
        Settings(wqb_cookie_string="mock_cookie=1"), http_client=client
    )

    start = time.monotonic()
    submitted = adapter.fetch_submitted_alphas(fail_open_on_rate_limit=True)
    elapsed = time.monotonic() - start

    assert elapsed < 0.5, f"Took too long ({elapsed:.2f}s); likely slept on 429"
    assert submitted == []


def test_sync_os_daily_pnl_db_first(monkeypatch: pytest.MonkeyPatch):
    """Verify that sync_os_daily_pnl uses local submission_store first and skips API fetch when DB has records."""
    monkeypatch.setattr(
        BrainDirectApiAdapter, "sync_os_daily_pnl", _REAL_SYNC_OS_DAILY_PNL
    )

    mock_sub_store = MagicMock()
    mock_alpha = MagicMock()
    mock_alpha.alpha_id = "alpha-db-1"
    mock_sub_store.list_submitted.return_value = [mock_alpha]

    adapter = BrainDirectApiAdapter(
        Settings(wqb_cookie_string="mock_cookie=1"), submission_store=mock_sub_store
    )
    adapter.fetch_submitted_alphas = MagicMock(return_value=[])  # type: ignore[assignment]
    adapter.fetch_alpha_daily_pnl = MagicMock(return_value={"2026-01-01": 100.0})  # type: ignore[assignment]

    _ = adapter.sync_os_daily_pnl(force_refresh=False)
    # Since DB already had records, it should use get_known_submitted_alphas and not call fetch_submitted_alphas
    assert not adapter.fetch_submitted_alphas.called
    assert adapter.fetch_alpha_daily_pnl.called


def test_sync_empty_store_does_not_repeat_failed_os_list_fetch(
    monkeypatch: pytest.MonkeyPatch,
):
    """A failed-open lookup in get_known_submitted_alphas is the only list attempt."""
    monkeypatch.setattr(
        BrainDirectApiAdapter, "sync_os_daily_pnl", _REAL_SYNC_OS_DAILY_PNL
    )
    adapter = BrainDirectApiAdapter(
        Settings(wqb_cookie_string="mock_cookie=1"), http_client=MagicMock()
    )
    adapter.submission_store = MagicMock()
    adapter.submission_store.list_submitted.return_value = []
    adapter.fetch_submitted_alphas = MagicMock(return_value=[])  # type: ignore[assignment]
    adapter.fetch_alpha_daily_pnl = MagicMock(return_value={})  # type: ignore[assignment]

    adapter.sync_os_daily_pnl(force_refresh=False)

    adapter.fetch_submitted_alphas.assert_called_once_with(fail_open_on_rate_limit=True)
    adapter.fetch_alpha_daily_pnl.assert_not_called()


def test_sync_force_refresh_empty_store_fetches_remote_only_once(
    monkeypatch: pytest.MonkeyPatch,
):
    """Forced refresh does not duplicate the empty-store fallback request."""
    monkeypatch.setattr(
        BrainDirectApiAdapter, "sync_os_daily_pnl", _REAL_SYNC_OS_DAILY_PNL
    )
    adapter = BrainDirectApiAdapter(
        Settings(wqb_cookie_string="mock_cookie=1"), http_client=MagicMock()
    )
    adapter.submission_store = MagicMock()
    adapter.submission_store.list_submitted.return_value = []
    adapter.fetch_submitted_alphas = MagicMock(return_value=[])  # type: ignore[assignment]
    adapter.fetch_alpha_daily_pnl = MagicMock(return_value={})  # type: ignore[assignment]

    adapter.sync_os_daily_pnl(force_refresh=True)

    adapter.fetch_submitted_alphas.assert_called_once_with(fail_open_on_rate_limit=True)


def test_sync_force_refresh_fetches_once_and_falls_back_to_local_records(
    monkeypatch: pytest.MonkeyPatch,
):
    """An empty forced refresh preserves available local submitted-alpha records."""
    monkeypatch.setattr(
        BrainDirectApiAdapter, "sync_os_daily_pnl", _REAL_SYNC_OS_DAILY_PNL
    )
    adapter = BrainDirectApiAdapter(
        Settings(wqb_cookie_string="mock_cookie=1"), http_client=MagicMock()
    )
    adapter.submission_store = MagicMock()
    local_alpha = MagicMock()
    local_alpha.alpha_id = "alpha-local"
    adapter.submission_store.list_submitted.return_value = [local_alpha]
    adapter.fetch_submitted_alphas = MagicMock(return_value=[])  # type: ignore[assignment]
    adapter.fetch_alpha_daily_pnl = MagicMock(return_value={})  # type: ignore[assignment]

    adapter.sync_os_daily_pnl(force_refresh=True)

    adapter.fetch_submitted_alphas.assert_called_once_with(fail_open_on_rate_limit=True)
    adapter.fetch_alpha_daily_pnl.assert_called_once_with(
        "alpha-local", client=adapter._http_client
    )


def test_fetch_alpha_daily_pnl_fail_open_on_429():
    """Verify that fetch_alpha_daily_pnl fails open returning empty dict on 429 without sleeping."""

    def rate_limit_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            429,
            headers={"Retry-After": "55"},
            json={"message": "Rate limit exceeded"},
        )

    client = httpx.Client(transport=httpx.MockTransport(rate_limit_handler))
    adapter = BrainDirectApiAdapter(
        Settings(wqb_cookie_string="mock_cookie=1"), http_client=client
    )

    start = time.monotonic()
    pnl = adapter.fetch_alpha_daily_pnl("alpha-fail-429", client=client)
    elapsed = time.monotonic() - start

    assert elapsed < 0.5
    assert pnl == {}
