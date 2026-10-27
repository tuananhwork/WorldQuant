"""Recordset endpoints answer 200 with an empty body (plus Retry-After) while still computing."""

from __future__ import annotations

import httpx

from brain_research.adapters.direct_api import BrainDirectApiAdapter
from brain_research.config import Settings

RECORDSET = {"records": [["2025-01-02", 1.5], ["2025-01-03", -0.5]]}


def _adapter(
    responses: list[httpx.Response],
) -> tuple[BrainDirectApiAdapter, list[int]]:
    calls: list[int] = []
    queue = list(responses)

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        return queue.pop(0) if len(queue) > 1 else queue[0]

    client = httpx.Client(transport=httpx.MockTransport(handler))
    adapter = BrainDirectApiAdapter(
        Settings(wqb_cookie_string="mock_cookie=1"), http_client=client
    )
    return adapter, calls


def _pending() -> httpx.Response:
    return httpx.Response(200, headers={"Retry-After": "0"}, content=b"")


def test_empty_recordset_response_is_polled_until_data_arrives() -> None:
    adapter, calls = _adapter([_pending(), httpx.Response(200, json=RECORDSET)])

    pnl = adapter.fetch_alpha_daily_pnl("alpha-1")

    assert pnl == {"2025-01-02": 1.5, "2025-01-03": -0.5}
    assert len(calls) == 2


def test_recordset_polling_is_bounded() -> None:
    adapter, calls = _adapter([_pending()])

    assert adapter.fetch_alpha_daily_pnl("alpha-1") == {}
    assert 1 < len(calls) <= 10


def test_empty_body_without_retry_after_is_still_an_error() -> None:
    adapter, calls = _adapter([httpx.Response(200, content=b"")])

    assert adapter.fetch_alpha_daily_pnl("alpha-1") == {}
    assert len(calls) == 1
