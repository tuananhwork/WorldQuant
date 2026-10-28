"""LLM retries must leave a bounded trace so slow stages are explainable."""

from __future__ import annotations

import logging
import re
from typing import Any

import httpx
import pytest
from pydantic import BaseModel

from brain_research.application.llm import OpenAICompatibleClient
from brain_research.config import Settings


class Output(BaseModel):
    alpha_name: str


def _response(status: int, content: str = "", text: str = "") -> httpx.Response:
    request = httpx.Request("POST", "http://llm.test/v1/chat/completions")
    if status == 200:
        return httpx.Response(
            200, request=request, json={"choices": [{"message": {"content": content}}]}
        )
    return httpx.Response(status, request=request, text=text)


def _client(
    responses: list[httpx.Response],
) -> tuple[OpenAICompatibleClient, list[int]]:
    client = OpenAICompatibleClient(Settings(llm_max_retries=5))
    calls: list[int] = []
    queue = list(responses)

    def post(*args: Any, **kwargs: Any) -> httpx.Response:
        calls.append(1)
        return queue.pop(0)

    client._client.post = post  # type: ignore[method-assign]
    return client, calls


def _retry_records(caplog: pytest.LogCaptureFixture) -> list[logging.LogRecord]:
    return [r for r in caplog.records if r.levelno >= logging.WARNING]


def test_transport_retries_are_logged_once_per_retry(
    caplog: pytest.LogCaptureFixture,
) -> None:
    client, calls = _client(
        [
            _response(503, text="busy"),
            _response(503, text="busy"),
            _response(200, '{"alpha_name": "a"}'),
        ]
    )

    with caplog.at_level(logging.WARNING):
        result = client.complete_json(
            system="s", user="u", response_model=Output, strict_schema=False
        )

    assert result.alpha_name == "a" and len(calls) == 3
    records = _retry_records(caplog)
    assert len(records) == 2
    assert all("503" in r.getMessage() for r in records)


def test_schema_mismatch_retries_report_the_validation_problem(
    caplog: pytest.LogCaptureFixture,
) -> None:
    client, calls = _client(
        [_response(200, "{}"), _response(200, '{"alpha_name": "a"}')]
    )

    with caplog.at_level(logging.WARNING):
        result = client.complete_json(
            system="s", user="u", response_model=Output, strict_schema=False
        )

    assert result.alpha_name == "a" and len(calls) == 2
    records = _retry_records(caplog)
    assert len(records) == 1
    assert "Output" in records[0].getMessage()
    assert "alpha_name" in records[0].getMessage()


def test_successful_first_attempt_logs_nothing(
    caplog: pytest.LogCaptureFixture,
) -> None:
    client, _ = _client([_response(200, '{"alpha_name": "a"}')])

    with caplog.at_level(logging.WARNING):
        client.complete_json(
            system="s", user="u", response_model=Output, strict_schema=False
        )

    assert _retry_records(caplog) == []


def test_transport_retry_warnings_report_how_long_the_attempt_took(
    caplog: pytest.LogCaptureFixture,
) -> None:
    client, _ = _client(
        [_response(503, text="busy"), _response(200, '{"alpha_name": "a"}')]
    )

    with caplog.at_level(logging.WARNING):
        client.complete_json(
            system="s", user="u", response_model=Output, strict_schema=False
        )

    assert re.search(r"after \d+(\.\d+)?s", _retry_records(caplog)[0].getMessage())


def _traced_generation(
    monkeypatch: pytest.MonkeyPatch,
) -> Any:
    from contextlib import contextmanager
    from unittest.mock import MagicMock

    from brain_research.application.tracing_core import LangfuseTracer

    observation = MagicMock()

    @contextmanager
    def trace(**_kwargs: Any) -> Any:
        yield observation

    monkeypatch.setattr(LangfuseTracer, "trace_generation", trace)
    return observation


def test_retried_generation_is_a_warning_listing_each_failed_attempt(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    observation = _traced_generation(monkeypatch)
    client, _ = _client(
        [
            _response(503, text="busy"),
            _response(200, "{}"),
            _response(200, '{"alpha_name": "a"}'),
        ]
    )
    client._sleep_backoff = lambda _attempt: None  # type: ignore[method-assign]

    client.complete_json(
        system="s", user="u", response_model=Output, strict_schema=False
    )

    update = observation.update.call_args.kwargs
    failures = update["metadata"]["attempt_failures"]
    assert len(failures) == 2
    assert failures[0].startswith("attempt 1:") and "503" in failures[0]
    assert failures[1].startswith("attempt 2:") and "alpha_name" in failures[1]
    assert update["metadata"]["total_attempts"] == 3
    assert update["level"] == "WARNING"
    assert update["status_message"].startswith("succeeded after 2 retries")
    assert "totalCost" not in update["metadata"]
    assert "usageDetails" not in update["metadata"]


def test_first_attempt_generation_keeps_default_level(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    observation = _traced_generation(monkeypatch)
    client, _ = _client([_response(200, '{"alpha_name": "a"}')])

    client.complete_json(
        system="s", user="u", response_model=Output, strict_schema=False
    )

    update = observation.update.call_args.kwargs
    assert update["metadata"]["attempt_failures"] == []
    assert "level" not in update
