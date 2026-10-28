"""Every completed LLM call is logged with its duration so slow tasks can be measured."""

from __future__ import annotations

import logging

import httpx
import pytest
from pydantic import BaseModel

from brain_research.application.llm import OpenAICompatibleClient
from brain_research.config import Settings
from brain_research.domain.run_events import PROGRESS_LOGGER_NAME


class _Answer(BaseModel):
    value: str


def test_successful_call_logs_task_duration_attempt_and_tokens(
    caplog: pytest.LogCaptureFixture,
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": '{"value": "ok"}'}}],
                "usage": {"prompt_tokens": 1200, "completion_tokens": 340},
            },
        )

    client = OpenAICompatibleClient(
        Settings(llm_base_url="http://llm.test/v1", llm_api_key="k")
    )
    client._client = httpx.Client(
        base_url="http://llm.test/v1", transport=httpx.MockTransport(handler)
    )

    progress = logging.getLogger(PROGRESS_LOGGER_NAME)
    progress.addHandler(caplog.handler)
    previous = (progress.level, progress.propagate)
    progress.setLevel(logging.INFO)
    progress.propagate = False
    try:
        client.complete_json(system="s", user="u", response_model=_Answer)
    finally:
        progress.removeHandler(caplog.handler)
        progress.setLevel(previous[0])
        progress.propagate = previous[1]

    lines = [r.getMessage() for r in caplog.records if "completed in" in r.getMessage()]
    assert len(lines) == 1
    assert lines[0].startswith("LLM request for _Answer completed in ")
    assert "attempt 1" in lines[0]
    assert "1200 in / 340 out tokens" in lines[0]
