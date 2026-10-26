"""Unit tests for the centralized LLM contracts architecture (ADR-197)."""

from __future__ import annotations

from typing import Any

import pytest
from pydantic import Field, ValidationError

from brain_research.llm_contracts.base import (
    BaseLLMTask,
    StepResult,
    StrictContractModel,
)
from brain_research.llm_contracts.base_agentic import BaseAgenticTask
from brain_research.llm_contracts.registry import get_task, list_tasks, register_task
from brain_research.llm_contracts.tools.base import BaseTool


class MockInput(StrictContractModel):
    query: str = Field(min_length=1)
    limit: int = Field(default=5, ge=1, le=10)


class MockOutput(StrictContractModel):
    summary: str
    confidence: float = Field(ge=0.0, le=1.0)


class MockLLMTask(BaseLLMTask[MockInput, MockOutput]):
    task_name = "mock_research_task"
    input_schema = MockInput
    output_schema = MockOutput
    default_temperature = 0.3

    def build_system_prompt(self, payload: MockInput) -> str:
        return "You are a quantitative research analyst."

    def build_user_prompt(self, payload: MockInput) -> str:
        return f"Research query: {payload.query} (limit {payload.limit})"


class DummyClient:
    """Mock client satisfying LLMClientProtocol."""

    def __init__(self, response_data: dict[str, Any] | None = None) -> None:
        self.response_data = response_data or {
            "summary": "Valid summary",
            "confidence": 0.95,
        }
        self.last_call: dict[str, Any] = {}

    def complete_json(
        self,
        *,
        system: str,
        user: str,
        response_model: type[Any],
        temperature: float = 0.5,
        max_tokens: int | None = None,
        metadata: dict[str, Any] | None = None,
        strict_schema: bool = True,
        name: str | None = None,
        **_kwargs: object,

    ) -> Any:
        self.last_call = {
            "system": system,
            "user": user,
            "response_model": response_model,
            "temperature": temperature,
            "metadata": metadata,
            "name": name,
        }
        return response_model.model_validate(self.response_data)

    def chat_turn(
        self,
        *,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        temperature: float = 0.2,
        metadata: dict[str, Any] | None = None,
    ) -> StepResult:
        return StepResult(
            content='{"summary": "From agentic turn", "confidence": 0.88}'
        )


def test_strict_contract_model_validation():
    """Verify StrictContractModel enforces immutability and forbids extra fields."""
    valid = MockInput(query="test_signal", limit=3)
    assert valid.query == "test_signal"
    assert valid.limit == 3

    # Forbidden extra field
    with pytest.raises(ValidationError):
        MockInput(query="test_signal", limit=3, unexpected_field="bad")  # type: ignore

    # Immutability check
    with pytest.raises(ValidationError):
        valid.query = "mutated"  # type: ignore


def test_base_llm_task_execution():
    """Verify BaseLLMTask validates input, formats prompt, and calls client."""
    task = MockLLMTask()
    client = DummyClient({"summary": "Alpha verified", "confidence": 0.99})
    payload = MockInput(query="momentum_acceleration", limit=5)

    result = task.execute(
        client, payload, temperature=0.7, metadata={"run_id": "test_run"}
    )

    assert isinstance(result, MockOutput)
    assert result.summary == "Alpha verified"
    assert result.confidence == 0.99
    assert client.last_call["system"] == "You are a quantitative research analyst."
    assert "Research query: momentum_acceleration (limit 5)" in client.last_call["user"]
    assert client.last_call["temperature"] == 0.7
    assert client.last_call["name"] == "llm:mock_research_task"
    assert client.last_call["metadata"]["run_id"] == "test_run"


class ToolArgs(StrictContractModel):
    field_name: str
    top_k: int = 5


class DummySearchTool(BaseTool[ToolArgs, list[str]]):
    name = "dummy_search"
    description = "Searches for catalog fields"
    args_schema = ToolArgs

    def run(self, args: ToolArgs) -> list[str]:
        return [f"{args.field_name}_{i}" for i in range(args.top_k)]


def test_base_tool_openai_schema_and_execution():
    """Verify BaseTool automatically generates OpenAI tool schema and validates arguments."""
    tool = DummySearchTool()
    openai_tool = tool.to_openai_tool()

    assert openai_tool["type"] == "function"
    assert openai_tool["function"]["name"] == "dummy_search"
    assert openai_tool["function"]["description"] == "Searches for catalog fields"
    assert "properties" in openai_tool["function"]["parameters"]
    assert "field_name" in openai_tool["function"]["parameters"]["properties"]

    # Valid execution
    res = tool.execute_raw({"field_name": "volume", "top_k": 2})
    assert res == ["volume_0", "volume_1"]

    # Invalid execution (missing required argument)
    with pytest.raises(ValidationError):
        tool.execute_raw({"top_k": 2})


class MockAgenticTask(BaseAgenticTask[MockInput, MockOutput]):
    task_name = "mock_agentic_task"
    input_schema = MockInput
    output_schema = MockOutput
    max_turns = 3

    def build_system_prompt(self, payload: MockInput) -> str:
        return "You are an autonomous quantitative research agent."

    def build_user_prompt(self, payload: MockInput) -> str:
        return f"Explore tools for: {payload.query}"

    def fallback_synthesis(
        self, payload: MockInput, observations: list[Any]
    ) -> MockOutput:
        return MockOutput(summary="Fallback deterministic summary", confidence=0.5)


def test_base_agentic_task_execution():
    """Verify BaseAgenticTask executes ReAct flow and parses output schema."""
    tool = DummySearchTool()
    agent_task = MockAgenticTask(tools=[tool])
    client = DummyClient()
    payload = MockInput(query="explore_data", limit=2)

    result = agent_task.execute(client, payload)
    assert isinstance(result, MockOutput)
    assert result.summary == "From agentic turn"
    assert result.confidence == 0.88


def test_task_registry():
    """Verify registry correctly stores and retrieves tasks."""
    task = MockLLMTask()
    register_task("mock_research", task)
    assert get_task("mock_research") is task
    assert "mock_research" in list_tasks()
