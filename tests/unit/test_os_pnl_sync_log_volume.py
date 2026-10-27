"""A bulk OS daily-PnL sync must not emit one warning per unavailable alpha."""

from __future__ import annotations

import logging
from unittest.mock import MagicMock

import httpx
import pytest

from brain_research.adapters.direct_api import BrainDirectApiAdapter
from brain_research.config import Settings

# Save unpatched reference at import time before conftest autouse fixture stubs it
_REAL_SYNC_OS_DAILY_PNL = BrainDirectApiAdapter.sync_os_daily_pnl


def _adapter_with_unreadable_pnl(alpha_count: int) -> BrainDirectApiAdapter:
    def not_json(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"<html>not json</html>")

    store = MagicMock()
    alphas = []
    for index in range(alpha_count):
        alpha = MagicMock()
        alpha.alpha_id = f"alpha-{index}"
        alphas.append(alpha)
    store.list_submitted.return_value = alphas
    return BrainDirectApiAdapter(
        Settings(wqb_cookie_string="mock_cookie=1"),
        http_client=httpx.Client(transport=httpx.MockTransport(not_json)),
        submission_store=store,
    )


@pytest.mark.parametrize("alpha_count", [3, 25])
def test_unreadable_pnl_logs_at_most_one_warning(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    alpha_count: int,
) -> None:
    monkeypatch.setattr(
        BrainDirectApiAdapter, "sync_os_daily_pnl", _REAL_SYNC_OS_DAILY_PNL
    )
    adapter = _adapter_with_unreadable_pnl(alpha_count)

    with caplog.at_level(logging.WARNING):
        adapter.sync_os_daily_pnl(force_refresh=False)

    pnl_warnings = [
        r
        for r in caplog.records
        if r.levelno >= logging.WARNING and "pnl" in r.getMessage().lower()
    ]
    assert len(pnl_warnings) <= 1
