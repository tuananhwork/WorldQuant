"""Token budgets: generous, explicit, and grown when a reply is cut off or comes back empty."""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest
from pydantic import BaseModel

from brain_research.application.llm import OpenAICompatibleClient
from brain_research.config import Settings
from brain_research.llm_contracts.base import BaseLLMTask
from brain_research.llm_contracts.generation.task import AlphaGenerationTask
from brain_research.llm_contracts.hypothesis.task import HypothesisBatchTask
from brain_research.llm_contracts.intent_grounding.task import IntentGroundingTask
from brain_research.llm_contracts.refinement.task import (
    AlphaRefinementTask,
    SyntaxRepairTask,
)
from brain_research.llm_contracts.strategist.task import StrategistDecisionTask
from brain_research.llm_contracts.synthesis.task import (
    FindingReflectionTask,
    ResearchIdeaSynthesisTask,
)

# Minimum budget per task: long structured replies (several expressions or hypotheses with
# rationale) need far more room than a one-expression repair.
TASK_FLOORS: dict[type[BaseLLMTask[Any, Any]], int] = {
    AlphaGenerationTask: 8192,
    AlphaRefinementTask: 8192,
    HypothesisBatchTask: 8192,
    SyntaxRepairTask: 2048,
    IntentGroundingTask: 4096,
    StrategistDecisionTask: 4096,
    ResearchIdeaSynthesisTask: 4096,
    FindingReflectionTask: 4096,
}


class _Answer(BaseModel):
    value: str


def _reply(content: str | None, finish: str = "stop") -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "choices": [
                {"message": {"content": content}, "finish_reason": finish},
            ],
            "usage": {},
        },
    )


def _client(
    replies: list[httpx.Response], sent: list[dict[str, Any]]
) -> OpenAICompatibleClient:
    queue = list(replies)

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(json.loads(request.content))
        return queue.pop(0) if len(queue) > 1 else queue[0]

    client = OpenAICompatibleClient(
        Settings(llm_base_url="http://llm.test/v1", llm_api_key="k")
    )
    client._client = httpx.Client(
        base_url="http://llm.test/v1", transport=httpx.MockTransport(handler)
    )
    client._sleep_backoff = lambda attempt: None  # type: ignore[method-assign]
    return client


def _budgets(sent: list[dict[str, Any]]) -> list[int]:
    return [body["max_tokens"] for body in sent]


def test_empty_reply_retries_with_a_larger_budget() -> None:
    sent: list[dict[str, Any]] = []
    client = _client([_reply(None), _reply('{"value": "ok"}')], sent)

    result = client.complete_json(
        system="s", user="u", response_model=_Answer, max_tokens=1000
    )

    assert result.value == "ok"
    assert _budgets(sent) == [1000, 2000]


def test_unterminated_json_retries_with_a_larger_budget() -> None:
    sent: list[dict[str, Any]] = []
    client = _client([_reply('{"value": "ab'), _reply('{"value": "ok"}')], sent)

    client.complete_json(system="s", user="u", response_model=_Answer, max_tokens=1000)

    assert _budgets(sent) == [1000, 2000]


def test_budget_growth_stops_at_the_ceiling() -> None:
    sent: list[dict[str, Any]] = []
    client = _client([_reply(None), _reply(None), _reply('{"value": "ok"}')], sent)

    client.complete_json(
        system="s", user="u", response_model=_Answer, max_tokens=10_000
    )

    assert _budgets(sent) == [10_000, 16_384, 16_384]


def test_a_well_formed_reply_with_the_wrong_shape_keeps_its_budget() -> None:
    sent: list[dict[str, Any]] = []
    client = _client([_reply('{"other": 1}'), _reply('{"value": "ok"}')], sent)

    client.complete_json(system="s", user="u", response_model=_Answer, max_tokens=1000)

    assert _budgets(sent) == [1000, 1000]


def test_requests_without_a_task_budget_get_the_client_default() -> None:
    sent: list[dict[str, Any]] = []
    client = _client([_reply('{"value": "ok"}')], sent)

    client.complete_json(system="s", user="u", response_model=_Answer)

    assert _budgets(sent) == [8192]


@pytest.mark.parametrize("task", list(TASK_FLOORS), ids=lambda t: t.__name__)
def test_every_llm_task_declares_a_generous_bounded_budget(
    task: type[BaseLLMTask[Any, Any]],
) -> None:
    budget = task.default_max_tokens

    assert isinstance(budget, int) and TASK_FLOORS[task] <= budget <= 16_384
