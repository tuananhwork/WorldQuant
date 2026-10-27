"""A rate-limited OS alpha fetch must produce one short warning line, not a multi-line trace."""

from __future__ import annotations

import logging

import httpx
import pytest

from brain_research.adapters.direct_api import BrainDirectApiAdapter
from brain_research.config import Settings


def _rate_limited_adapter() -> BrainDirectApiAdapter:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            429, headers={"Retry-After": "52"}, json={"message": "Rate limit exceeded"}
        )

    client = httpx.Client(transport=httpx.MockTransport(handler))
    return BrainDirectApiAdapter(
        Settings(wqb_cookie_string="mock_cookie=1"), http_client=client
    )


def test_rate_limited_os_fetch_logs_a_single_short_warning(
    caplog: pytest.LogCaptureFixture,
) -> None:
    adapter = _rate_limited_adapter()

    with caplog.at_level(logging.WARNING):
        records = adapter.fetch_submitted_alphas(fail_open_on_rate_limit=True)

    assert records == []
    warnings = [r for r in caplog.records if r.levelno >= logging.WARNING]
    assert len(warnings) == 1
    message = warnings[0].getMessage()
    assert "\n" not in message
    assert len(message) <= 120
