"""GeneratedAlphaBatch must survive harmless LLM variance but still reject unusable output."""

from __future__ import annotations

from typing import Any

import httpx
import pytest
from pydantic import ValidationError

from brain_research.application.llm import OpenAICompatibleClient
from brain_research.config import Settings
from brain_research.llm_contracts.generation.schemas import GeneratedAlphaBatch

GOOD = {"hypothesis": "h", "candidates": [{"expression": "rank(close)"}]}


def _with(**changes: Any) -> dict[str, Any]:
    return {**GOOD, **changes}


@pytest.mark.parametrize(
    "payload",
    [
        _with(reasoning="step by step ..."),
        _with(candidates=[{"expression": "rank(close)", "confidence": 0.7}]),
        {"candidates": [{"expression": "rank(close)"}]},
        _with(hypothesis="x" * 3000),
        _with(lineage_id="y" * 500, context_snapshot_hash="z" * 300),
        _with(hypothesis_id=12345, lineage_id=["a", "b"]),
    ],
    ids=[
        "extra-batch-key",
        "extra-candidate-key",
        "missing-hypothesis",
        "overlong-hypothesis",
        "overlong-echo-ids",
        "wrong-typed-echo-ids",
    ],
)
def test_harmless_variance_is_tolerated(payload: dict[str, Any]) -> None:
    batch = GeneratedAlphaBatch.model_validate(payload)

    assert batch.expressions == ["rank(close)"]
    assert len(batch.hypothesis) <= 1024
    for echo in (batch.hypothesis_id, batch.lineage_id):
        assert echo is None or len(echo) <= 128
    assert batch.context_snapshot_hash is None or len(batch.context_snapshot_hash) <= 64


@pytest.mark.parametrize(
    "payload",
    [
        {"hypothesis": "h"},
        _with(candidates=[]),
        _with(candidates=[{"rationale": "no expression"}]),
        _with(candidates=[{"expression": 42}]),
        _with(candidates="rank(close)"),
    ],
    ids=[
        "no-candidates",
        "empty-candidates",
        "no-expression",
        "non-string-expression",
        "not-a-list",
    ],
)
def test_unusable_output_is_still_rejected(payload: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        GeneratedAlphaBatch.model_validate(payload)


def test_provider_schema_stays_strict() -> None:
    schema = GeneratedAlphaBatch.model_json_schema()

    assert schema["additionalProperties"] is False
    assert schema["properties"]["candidates"]["minItems"] >= 1


def _response(content: str, finish_reason: str) -> httpx.Response:
    request = httpx.Request("POST", "http://llm.test/v1/chat/completions")
    return httpx.Response(
        200,
        request=request,
        json={
            "choices": [
                {"message": {"content": content}, "finish_reason": finish_reason}
            ]
        },
    )


def test_truncated_output_is_retried_with_a_larger_token_budget() -> None:
    client = OpenAICompatibleClient(Settings(llm_max_retries=3))
    budgets: list[int | None] = []
    queue = [
        _response('{"hypothesis": "h", "candidates": [{"expression": "rank(', "length"),
        _response(
            '{"hypothesis": "h", "candidates": [{"expression": "rank(close)"}]}', "stop"
        ),
    ]

    def post(*args: Any, **kwargs: Any) -> httpx.Response:
        budgets.append(kwargs["json"].get("max_tokens"))
        return queue.pop(0)

    client._client.post = post  # type: ignore[method-assign]

    batch = client.complete_json(
        system="s",
        user="u",
        response_model=GeneratedAlphaBatch,
        max_tokens=2048,
        strict_schema=False,
    )

    assert batch.expressions == ["rank(close)"]
    assert budgets[0] == 2048
    assert budgets[1] is not None and budgets[1] > 2048
