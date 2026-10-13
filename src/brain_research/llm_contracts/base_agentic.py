"""Base class for multi-turn agentic tasks with tool calling (ADR-197)."""

from __future__ import annotations

import json
import logging
from abc import ABC, abstractmethod
from typing import Any, Generic, TypeVar

from brain_research.llm_contracts.base import (
    LLMClientProtocol,
    StrictContractModel,
)
from brain_research.llm_contracts.tools.base import BaseTool

logger = logging.getLogger(__name__)

InputT = TypeVar("InputT", bound=StrictContractModel)
OutputT = TypeVar("OutputT", bound=StrictContractModel)


class BaseAgenticTask(Generic[InputT, OutputT], ABC):
    """Encapsulates a multi-turn ReAct loop with tools and a final structured response."""

    task_name: str
    input_schema: type[InputT]
    output_schema: type[OutputT]
    max_turns: int = 5
    default_temperature: float = 0.2

    def __init__(self, tools: list[BaseTool[Any, Any]]) -> None:
        self.tools = {tool.name: tool for tool in tools}

    @abstractmethod
    def build_system_prompt(self, payload: InputT) -> str:
        """Construct the system prompt for the agent."""
        ...

    @abstractmethod
    def build_user_prompt(self, payload: InputT) -> str:
        """Construct the initial user prompt for the agent."""
        ...

    @abstractmethod
    def fallback_synthesis(
        self, payload: InputT, observations: list[Any]
    ) -> OutputT:
        """Deterministic fallback synthesis when LLM tool-calling fails or times out."""
        ...

    def execute(
        self,
        client: LLMClientProtocol,
        payload: InputT,
        *,
        temperature: float | None = None,
        max_turns: int | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> OutputT:
        """Execute the multi-turn ReAct loop and return the strictly typed final contract."""
        if not isinstance(payload, self.input_schema):
            payload = self.input_schema.model_validate(payload)

        openai_tools = [tool.to_openai_tool() for tool in self.tools.values()]
        system_prompt = self.build_system_prompt(payload)
        user_prompt = self.build_user_prompt(payload)

        messages: list[dict[str, Any]] = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ]
        observations: list[Any] = []
        effective_turns = max_turns or self.max_turns
        effective_temp = (
            temperature if temperature is not None else self.default_temperature
        )

        for turn in range(effective_turns):
            try:
                step_res = client.chat_turn(
                    messages=messages,
                    tools=openai_tools,
                    temperature=effective_temp,
                )
            except Exception as exc:
                logger.warning(
                    "%s [Turn %d]: LLM chat_turn failed (%s)",
                    self.task_name,
                    turn + 1,
                    exc,
                )
                break

            if step_res.tool_calls:
                messages.append(step_res.assistant_message)
                for tc in step_res.tool_calls:
                    fn_name = tc.get("name", "")
                    fn_args = tc.get("arguments", {})
                    tc_id = tc.get("id", f"call_{turn}")
                    tool = self.tools.get(fn_name)

                    if not tool:
                        obs = {"error": f"Tool '{fn_name}' not registered"}
                    else:
                        try:
                            obs = tool.execute_raw(
                                json.loads(fn_args)
                                if isinstance(fn_args, str)
                                else fn_args
                            )
                            observations.append(obs)
                        except Exception as tool_exc:
                            obs = {"error": f"Tool execution failed: {tool_exc}"}

                    # Bound observations to avoid token overflow
                    obs_str = json.dumps(obs)
                    if len(obs_str) > 2000:
                        obs_str = obs_str[:2000] + "... [truncated]"

                    messages.append(
                        {
                            "role": "tool",
                            "tool_call_id": tc_id,
                            "content": obs_str,
                        }
                    )
                continue

            if step_res.content:
                clean_content = (
                    step_res.content.strip().strip("`").removeprefix("json").strip()
                )
                try:
                    return self.output_schema.model_validate_json(clean_content)
                except Exception:
                    pass

        # If loop exited without structured output, attempt structured completion fallback
        try:
            summary_obs = json.dumps(observations[:15])[:3000]
            fallback_user = (
                f"{user_prompt}\n\nTool Observations:\n{summary_obs}\n\n"
                f"Formulate the authoritative final contract strictly matching {self.output_schema.__name__}."
            )
            res_fallback = client.complete_json(
                system=system_prompt,
                user=fallback_user,
                response_model=self.output_schema,
                temperature=0.1,
                metadata=metadata,
                name=f"llm:{self.task_name}:finalize",
            )
            validated_res = (
                res_fallback
                if isinstance(res_fallback, self.output_schema)
                else self.output_schema.model_validate(res_fallback)
            )
            if hasattr(validated_res, "final_selected_fields") and not getattr(
                validated_res, "final_selected_fields"
            ):
                logger.warning(
                    "%s: LLM returned empty final_selected_fields, invoking deterministic fallback",
                    self.task_name,
                )
                return self.fallback_synthesis(payload, observations)
            return validated_res
        except Exception as final_exc:
            logger.warning(
                "%s: structured fallback completion failed (%s), invoking deterministic fallback",
                self.task_name,
                final_exc,
            )
            return self.fallback_synthesis(payload, observations)
