"""A per-request read timeout reaches the HTTP transport; without one the client default applies."""

from __future__ import annotations

from typing import Any

import httpx
from pydantic import BaseModel

from brain_research.application.llm import OpenAICompatibleClient
from brain_research.config import Settings


class _Answer(BaseModel):
    value: str


def _client(captured: dict[str, Any]) -> OpenAICompatibleClient:
    def handler(request: httpx.Request) -> httpx.Response:
        captured["timeout"] = request.extensions.get("timeout")
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": '{"value": "ok"}'}}],
                "usage": {},
            },
        )

    client = OpenAICompatibleClient(
        Settings(
            llm_base_url="http://llm.test/v1", llm_api_key="k", llm_timeout_seconds=300
        )
    )
    client._client = httpx.Client(
        base_url="http://llm.test/v1",
        transport=httpx.MockTransport(handler),
        timeout=httpx.Timeout(300.0, connect=10.0),
    )
    return client


def test_request_timeout_overrides_the_client_default() -> None:
    captured: dict[str, Any] = {}

    result = _client(captured).complete_json(
        system="s", user="u", response_model=_Answer, timeout_seconds=45.0
    )

    assert result.value == "ok"
    assert captured["timeout"]["read"] == 45.0
    assert captured["timeout"]["connect"] == 10.0


def test_default_timeout_applies_without_an_override() -> None:
    captured: dict[str, Any] = {}

    _client(captured).complete_json(system="s", user="u", response_model=_Answer)

    assert captured["timeout"]["read"] == 300.0
