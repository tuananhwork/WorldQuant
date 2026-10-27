"""GET /alphas/{id}/check is asynchronous: an empty body means "still computing, ask again"."""

from __future__ import annotations

import logging

import httpx
import pytest

from brain_research.adapters.direct_api import BrainDirectApiAdapter
from brain_research.config import Settings

READY = {
    "is": {
        "checks": [
            {"name": "LOW_SHARPE", "result": "PASS", "value": 1.75},
            {"name": "SELF_CORRELATION", "result": "PASS", "value": 0.4564},
        ]
    }
}
PENDING = {
    "is": {"checks": [{"name": "SELF_CORRELATION", "result": "PENDING"}]},
}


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


def _empty() -> httpx.Response:
    return httpx.Response(200, headers={"Retry-After": "0"}, content=b"")


def test_ready_response_needs_a_single_request() -> None:
    adapter, calls = _adapter([httpx.Response(200, json=READY)])

    checks = adapter.fetch_alpha_check("alpha-1")

    assert checks["SELF_CORRELATION"]["value"] == 0.4564
    assert len(calls) == 1


def test_empty_body_is_polled_until_the_checks_are_ready() -> None:
    adapter, calls = _adapter([_empty(), _empty(), httpx.Response(200, json=READY)])

    checks = adapter.fetch_alpha_check("alpha-1")

    assert checks["SELF_CORRELATION"]["result"] == "PASS"
    assert len(calls) == 3


def test_pending_self_correlation_is_polled_until_resolved() -> None:
    adapter, calls = _adapter(
        [httpx.Response(200, json=PENDING), httpx.Response(200, json=READY)]
    )

    checks = adapter.fetch_alpha_check("alpha-1")

    assert checks["SELF_CORRELATION"]["value"] == 0.4564
    assert len(calls) == 2


def test_polling_is_bounded_when_the_platform_never_finishes(
    caplog: pytest.LogCaptureFixture,
) -> None:
    adapter, calls = _adapter([_empty()])

    with caplog.at_level(logging.WARNING):
        checks = adapter.fetch_alpha_check("alpha-1")

    assert checks == {}
    assert 1 < len(calls) <= 20
    assert any("alpha-1" in r.getMessage() for r in caplog.records)


def test_non_200_status_is_not_polled_and_is_reported(
    caplog: pytest.LogCaptureFixture,
) -> None:
    adapter, calls = _adapter([httpx.Response(500)])

    with caplog.at_level(logging.WARNING):
        assert adapter.fetch_alpha_check("alpha-1") == {}

    assert len(calls) == 1
    assert any("alpha-1" in r.getMessage() for r in caplog.records)


def test_expired_session_is_renewed_and_the_check_resent(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[int] = []
    queue = [httpx.Response(401), httpx.Response(200, json=READY)]

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        return queue.pop(0)

    adapter = BrainDirectApiAdapter(
        Settings(
            wqb_cookie_string="mock_cookie=1",
            wqb_email="user@example.com",
            wqb_password="secret",
        ),
        http_client=httpx.Client(transport=httpx.MockTransport(handler)),
    )
    renewals: list[bool] = []

    def fake_renew(**kwargs: object) -> str:
        renewals.append(bool(kwargs.get("force_refresh")))
        return "renewed=1"

    monkeypatch.setattr(adapter.auth_session, "get_cookie_header", fake_renew)

    checks = adapter.fetch_alpha_check("alpha-1")

    assert checks["SELF_CORRELATION"]["value"] == 0.4564
    assert renewals.count(True) == 1
    assert len(calls) == 2
