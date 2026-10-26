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


def _discovered_field_buckets(observations: list[Any]) -> list[list[tuple[str, str]]]:
    """Per-observation (name, prompt line) pairs for valid discovered catalog fields."""
    per_obs_lines: list[list[tuple[str, str]]] = []
    for obs in observations:
        obs_bucket: list[tuple[str, str]] = []
        items = obs if isinstance(obs, list) else [obs]
        for item in items:
            if isinstance(item, dict) and "name" in item:
                if item.get("is_valid_catalog_field") is False or "error" in item:
                    continue
                fname = str(item["name"]).strip()
                cat = str(item.get("category", "") or "").strip()
                ds = str(item.get("dataset_id", "") or "").strip()
                desc = str(item.get("description", "") or "").strip()[:120]
                if not cat and not ds and not desc:
                    continue
                obs_bucket.append(
                    (
                        fname,
                        f"- {fname} [category={cat}, dataset={ds}, description={desc}]",
                    )
                )
            elif isinstance(item, str) and item.strip():
                obs_bucket.append((item.strip(), f"- {item.strip()}"))
        if obs_bucket:
            per_obs_lines.append(obs_bucket)
    return per_obs_lines


def _summarize_discovered_fields(observations: list[Any]) -> str:
    """Interleave discovered fields across tool observations, deduplicated, capped at 60."""
    per_obs_lines = _discovered_field_buckets(observations)
    clean_lines: list[str] = []
    seen_fnames: set[str] = set()
    max_len = max((len(b) for b in per_obs_lines), default=0)
    for idx in range(max_len):
        for bucket in per_obs_lines:
            if idx < len(bucket):
                fname, formatted_line = bucket[idx]
                if fname not in seen_fnames:
                    seen_fnames.add(fname)
                    clean_lines.append(formatted_line)
    if not clean_lines:
        return "No fields discovered from tool calls."
    return "\n".join(clean_lines[:60])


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
    def fallback_synthesis(self, payload: InputT, observations: list[Any]) -> OutputT:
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
        structured = self._run_tool_turns(
            client,
            messages,
            openai_tools,
            observations,
            turns=max_turns or self.max_turns,
            temperature=(
                temperature if temperature is not None else self.default_temperature
            ),
            metadata=metadata,
        )
        if structured is not None:
            return structured
        return self._finalize(
            client, payload, system_prompt, user_prompt, observations, metadata
        )

    def _run_tool_turns(
        self,
        client: LLMClientProtocol,
        messages: list[dict[str, Any]],
        openai_tools: list[Any],
        observations: list[Any],
        *,
        turns: int,
        temperature: float,
        metadata: dict[str, Any] | None,
    ) -> OutputT | None:
        """Alternate chat turns and tool calls until the model emits a valid contract."""
        for turn in range(turns):
            try:
                step_res = client.chat_turn(
                    messages=messages,
                    tools=openai_tools,
                    temperature=temperature,
                    metadata={
                        **(metadata or {}),
                        "task_name": self.task_name,
                        "turn": turn + 1,
                    },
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
                    self._execute_tool_call(tc, turn, messages, observations)
                continue

            if step_res.content:
                clean_content = (
                    step_res.content.strip().strip("`").removeprefix("json").strip()
                )
                try:
                    return self.output_schema.model_validate_json(clean_content)
                except Exception:
                    logger.debug("Suppressed exception in execute()", exc_info=True)
        return None

    def _execute_tool_call(
        self,
        tc: dict[str, Any],
        turn: int,
        messages: list[dict[str, Any]],
        observations: list[Any],
    ) -> None:
        """Run one requested tool and append its bounded observation as a tool message."""
        fn_name = tc.get("name", "")
        fn_args = tc.get("arguments", {})
        tc_id = tc.get("id", f"call_{turn}")
        tool = self.tools.get(fn_name)

        if not tool:
            obs: Any = {"error": f"Tool '{fn_name}' not registered"}
        else:
            try:
                obs = tool.execute_raw(
                    json.loads(fn_args) if isinstance(fn_args, str) else fn_args
                )
                observations.append(obs)
            except Exception as tool_exc:
                obs = {"error": f"Tool execution failed: {tool_exc}"}

        # Bound observations to avoid token overflow
        obs_str = json.dumps(obs)
        if len(obs_str) > 2000:
            obs_str = obs_str[:2000] + "... [truncated]"

        messages.append({"role": "tool", "tool_call_id": tc_id, "content": obs_str})

    def _finalize(
        self,
        client: LLMClientProtocol,
        payload: InputT,
        system_prompt: str,
        user_prompt: str,
        observations: list[Any],
        metadata: dict[str, Any] | None,
    ) -> OutputT:
        """Structured completion with a diagnostic reprompt, then the fail-closed fallback."""
        summary_obs = _summarize_discovered_fields(observations)
        base_fallback_user = (
            f"{user_prompt}\n\nDISCOVERED CANDIDATE CATALOG FIELDS FROM TOOL CALLS:\n{summary_obs}\n\n"
            f"Formulate the authoritative final contract strictly matching {self.output_schema.__name__}. "
            "You MUST select verified catalog datafields for every required concept and populate final_selected_fields."
        )

        current_user_msg = base_fallback_user
        last_error = ""
        max_finalize_attempts = 2

        for attempt in range(max_finalize_attempts):
            try:
                res_fallback = client.complete_json(
                    system=system_prompt,
                    user=current_user_msg,
                    response_model=self.output_schema,
                    temperature=0.1 + attempt * 0.1,
                    metadata=metadata,
                    name=f"llm:{self.task_name}:finalize",
                )
                return (
                    res_fallback
                    if isinstance(res_fallback, self.output_schema)
                    else self.output_schema.model_validate(res_fallback)
                )
            except Exception as val_exc:
                last_error = str(val_exc)
                logger.warning(
                    "%s [Finalize Attempt %d/%d]: Strict schema validation failed (%s), reprompting LLM",
                    self.task_name,
                    attempt + 1,
                    max_finalize_attempts,
                    val_exc,
                )
                current_user_msg = (
                    f"{base_fallback_user}\n\n"
                    f"CRITICAL SCHEMA REPROMPT: Your previous output violated the strict contract schema:\n"
                    f"Validation error: {val_exc}\n"
                    f"You MUST provide at least one catalog datafield in mapped_concepts and "
                    f"include the non-empty deduplicated list in final_selected_fields. Return valid JSON only."
                )

        # [GUARD:FAIL_CLOSED] Fail-closed: Never patch or synthesize fake contracts in Python (ADR-212, ADR-213)
        if hasattr(self, "fallback_synthesis") and callable(
            getattr(self, "fallback_synthesis")
        ):
            logger.warning(
                "%s: All schema finalize attempts failed (%s). Invoking fallback_synthesis.",
                self.task_name,
                last_error,
            )
            return self.fallback_synthesis(payload, observations)

        logger.error(
            "%s: All schema finalize attempts failed (%s). Failing closed.",
            self.task_name,
            last_error,
        )
        raise RuntimeError(
            f"{self.task_name} strict schema validation failed after {max_finalize_attempts} attempts: {last_error}"
        )
