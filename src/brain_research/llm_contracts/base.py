"""Core protocol and base models for the LLM contracts layer (ADR-197)."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any, Generic, Protocol, TypeVar, runtime_checkable

from pydantic import BaseModel, ConfigDict, Field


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
        import inspect

        if not isinstance(input_data, self.input_schema):
            input_data = self.input_schema.model_validate(input_data)

        system_prompt = self.build_system_prompt(input_data)
        user_prompt = self.build_user_prompt(input_data)

        effective_temp = (
            temperature if temperature is not None else self.default_temperature
        )
        effective_max_tokens = (
            max_tokens if max_tokens is not None else self.default_max_tokens
        )
        effective_metadata = {
            "task_name": self.task_name,
            **(metadata or {}),
        }

        call_kwargs: dict[str, Any] = {
            "system": system_prompt,
            "user": user_prompt,
            "response_model": self.output_schema,
            "temperature": effective_temp,
        }

        try:
            params = inspect.signature(client.complete_json).parameters
            accepts_kwargs = any(
                p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values()
            )
            if accepts_kwargs or "max_tokens" in params:
                if effective_max_tokens is not None:
                    call_kwargs["max_tokens"] = effective_max_tokens
            if accepts_kwargs or "metadata" in params:
                call_kwargs["metadata"] = effective_metadata
            if accepts_kwargs or "strict_schema" in params:
                call_kwargs["strict_schema"] = strict_schema
            if accepts_kwargs or "name" in params:
                call_kwargs["name"] = f"llm:{self.task_name}"
        except Exception:
            call_kwargs.update(
                {
                    "max_tokens": effective_max_tokens,
                    "metadata": effective_metadata,
                    "strict_schema": strict_schema,
                    "name": f"llm:{self.task_name}",
                }
            )

        from typing import cast

        res = client.complete_json(**call_kwargs)
        if isinstance(res, self.output_schema) or (
            hasattr(res, "conclusion")
            and self.output_schema.__name__ == "SynthesisReflection"
        ):
            return cast(OutputT, res)
        return self.output_schema.model_validate(res)
