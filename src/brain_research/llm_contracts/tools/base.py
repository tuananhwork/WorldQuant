"""Base class and protocol for Pydantic-driven LLM tools (ADR-197)."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any, Generic, TypeVar

from pydantic import BaseModel

ArgsT = TypeVar("ArgsT", bound=BaseModel)
ReturnT = TypeVar("ReturnT")


class BaseTool(Generic[ArgsT, ReturnT], ABC):
    """Abstract base tool with automatic OpenAI tool schema extraction from Pydantic."""

    name: str
    description: str
    args_schema: type[ArgsT]

    def to_openai_tool(self) -> dict[str, Any]:
        """Generate OpenAI-compatible tool definition from Pydantic schema."""
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.args_schema.model_json_schema(),
            },
        }

    def execute_raw(self, raw_args: dict[str, Any]) -> ReturnT:
        """Validate raw arguments dictionary through Pydantic and execute handler."""
        validated_args = self.args_schema.model_validate(raw_args)
        return self.run(validated_args)

    @abstractmethod
    def run(self, args: ArgsT) -> ReturnT:
        """Domain handler logic receiving strictly validated arguments."""
        ...
