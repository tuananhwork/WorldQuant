"""Core protocol and base models for the LLM contracts layer (ADR-197)."""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Callable
from typing import Any, Generic, Protocol, TypeVar, runtime_checkable

from pydantic import BaseModel, ConfigDict, Field


def known_keys_only(model: type[BaseModel], data: Any) -> Any:
    """Drop keys the contract does not define: extra LLM commentary must not void a response."""
    if isinstance(data, dict):
        return {key: value for key, value in data.items() if key in model.model_fields}
    return data


def bounded_text(limit: int) -> Callable[[Any], Any]:
    """Coerce a narrative or echoed-id field to a string of at most ``limit`` characters.

    Free text carries no semantics the pipeline relies on, and runaway generation in it must
    not discard an otherwise usable response. Fields that feed formulas or identifiers stay
    strict.
    """

    def coerce(value: Any) -> Any:
        if value is None:
            return None
        return (value if isinstance(value, str) else str(value))[:limit]

    return coerce


class StrictContractModel(BaseModel):
    """Immutable, strictly validated model for all LLM inputs and outputs."""

    model_config = ConfigDict(frozen=True, extra="forbid")


class StepResult(StrictContractModel):
    """Encapsulates a single step result from an LLM chat/tool interaction."""

    content: str | None = None
    tool_calls: list[dict[str, Any]] = Field(default_factory=list)
    assistant_message: dict[str, Any] = Field(default_factory=dict)
    finish_reason: str = "stop"


InputT = TypeVar("InputT", bound=StrictContractModel)
OutputT = TypeVar("OutputT", bound=StrictContractModel)


@runtime_checkable
class LLMClientProtocol(Protocol):
    """Protocol for provider-neutral LLM invocation across production and tests."""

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
        timeout_seconds: float | None = None,
    ) -> Any:
        """Produce a structured completion conforming to response_model."""
        ...

    def chat_turn(
        self,
        *,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        temperature: float = 0.2,
        metadata: dict[str, Any] | None = None,
    ) -> StepResult:
        """Perform a single chat turn optionally supplying tools."""
        ...


class BaseLLMTask(Generic[InputT, OutputT], ABC):
    """Encapsulates an executable contract for single-turn structured LLM tasks."""

    task_name: str
    input_schema: type[InputT]
    output_schema: type[OutputT]
    default_temperature: float = 0.5
    default_max_tokens: int | None = None
    # Read timeout for one request; None keeps the client default.
    default_timeout_seconds: float | None = None

    @abstractmethod
    def build_system_prompt(self, payload: InputT) -> str:
        """Build a system prompt conforming to LLM_PROMPT_RULES (100% English, no hardcoded sample alphas)."""
        ...

    @abstractmethod
    def build_user_prompt(self, payload: InputT) -> str:
        """Build a user prompt from the validated InputT model."""
        ...

    def execute(
        self,
        client: LLMClientProtocol,
        input_data: InputT,
        *,
        temperature: float | None = None,
        max_tokens: int | None = None,
        metadata: dict[str, Any] | None = None,
        strict_schema: bool = True,
    ) -> OutputT:
        """Execute end-to-end task with typed validation and tracing."""
        if not isinstance(input_data, self.input_schema):
            input_data = self.input_schema.model_validate(input_data)

        effective_temp = (
            temperature if temperature is not None else self.default_temperature
        )
        effective_max_tokens = (
            max_tokens if max_tokens is not None else self.default_max_tokens
        )
        optional: dict[str, Any] = (
            {} if effective_max_tokens is None else {"max_tokens": effective_max_tokens}
        )
        if self.default_timeout_seconds is not None:
            optional["timeout_seconds"] = self.default_timeout_seconds
        res = client.complete_json(
            system=self.build_system_prompt(input_data),
            user=self.build_user_prompt(input_data),
            response_model=self.output_schema,
            temperature=effective_temp,
            metadata={"task_name": self.task_name, **(metadata or {})},
            strict_schema=strict_schema,
            name=f"llm:{self.task_name}",
            **optional,
        )
        if isinstance(res, self.output_schema):
            return res
        return self.output_schema.model_validate(res)
