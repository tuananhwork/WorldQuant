"""Tasks can be routed to their own model; everything else keeps the configured model."""

from __future__ import annotations

import json
from typing import Any

import httpx
from pydantic import BaseModel

from brain_research.application.llm import OpenAICompatibleClient
from brain_research.config import Settings
from brain_research.llm_contracts.refinement.schemas import SyntaxRepairResponse


class _Answer(BaseModel):
    value: str


def _client(
    settings: Settings, sent: list[dict[str, Any]], content: str
) -> OpenAICompatibleClient:
    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(json.loads(request.content))
        return httpx.Response(
            200, json={"choices": [{"message": {"content": content}}], "usage": {}}
        )

    client = OpenAICompatibleClient(settings)
    client._client = httpx.Client(
        base_url="http://llm.test/v1", transport=httpx.MockTransport(handler)
    )
    return client


def test_mapped_task_uses_its_own_model() -> None:
    sent: list[dict[str, Any]] = []
    settings = Settings(
        llm_base_url="http://llm.test/v1",
        llm_api_key="k",
        llm_model_name="main-model",
        llm_task_models={"SyntaxRepairResponse": "fast-model"},
    )
    client = _client(settings, sent, '{"expression": "rank(close)"}')

    client.complete_json(system="s", user="u", response_model=SyntaxRepairResponse)

    assert sent[0]["model"] == "fast-model"


def test_unmapped_task_keeps_the_configured_model() -> None:
    sent: list[dict[str, Any]] = []
    settings = Settings(
        llm_base_url="http://llm.test/v1",
        llm_api_key="k",
        llm_model_name="main-model",
        llm_task_models={"SyntaxRepairResponse": "fast-model"},
    )
    client = _client(settings, sent, '{"value": "ok"}')

    client.complete_json(system="s", user="u", response_model=_Answer)

    assert sent[0]["model"] == "main-model"


def test_syntax_repair_is_routed_off_the_main_model_by_default() -> None:
    settings = Settings(llm_model_name="main-model")

    assert settings.llm_task_models.get("SyntaxRepairResponse") not in (
        None,
        "main-model",
    )


def test_alpha_refinement_is_routed_off_the_main_model_by_default() -> None:
    # Replay of 12 live refinement requests: the reasoning main model took a median 67s
    # (gateway disconnects on long replies); a fast model answered in 3s, all valid.
    settings = Settings(llm_model_name="main-model")

    assert settings.llm_task_models.get("AlphaRefinementResponse") not in (
        None,
        "main-model",
    )
