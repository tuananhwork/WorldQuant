"""Hypothesis Formulation Task Implementation."""

from __future__ import annotations

from typing import Any

from brain_research.llm_contracts.base import BaseLLMTask, LLMClientProtocol
from brain_research.llm_contracts.hypothesis.prompts import (
    HYPOTHESIS_SYSTEM_PROMPT,
    build_hypothesis_user_prompt,
)
from brain_research.llm_contracts.hypothesis.schemas import (
    HypothesisFormulation,
    HypothesisInput,
    ResearchHypothesisBatch,
)


class HypothesisBatchTask(BaseLLMTask[HypothesisInput, ResearchHypothesisBatch]):
    """Task for formulating or pivoting hypotheses with fallback to single formulation."""

    task_name = "ResearchHypothesisBatch"
    input_schema = HypothesisInput
    output_schema = ResearchHypothesisBatch
    default_temperature = 0.5

    def build_system_prompt(self, payload: HypothesisInput) -> str:
        if payload.custom_system_prompt:
            return payload.custom_system_prompt
        return HYPOTHESIS_SYSTEM_PROMPT

    def build_user_prompt(self, payload: HypothesisInput) -> str:
        return build_hypothesis_user_prompt(payload)

    def _call_client(
        self,
        client: LLMClientProtocol,
        *,
        system: str,
        user: str,
        response_model: type[Any],
        metadata: dict[str, Any] | None,
        name: str,
    ) -> Any:
        import inspect

        kwargs: dict[str, Any] = {
            "system": system,
            "user": user,
            "response_model": response_model,
            "temperature": self.default_temperature,
        }
        try:
            params = inspect.signature(client.complete_json).parameters
            accepts_kwargs = any(
                p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values()
            )
            if accepts_kwargs or "metadata" in params:
                kwargs["metadata"] = metadata
            if accepts_kwargs or "strict_schema" in params:
                kwargs["strict_schema"] = False
            if accepts_kwargs or "name" in params:
                kwargs["name"] = name
        except Exception:
            kwargs.update(
                {
                    "metadata": metadata,
                    "strict_schema": False,
                    "name": name,
                }
            )
        return client.complete_json(**kwargs)

    def execute_with_fallback(
        self,
        client: LLMClientProtocol,
        input_data: HypothesisInput,
        *,
        metadata: dict[str, Any] | None = None,
    ) -> ResearchHypothesisBatch:
        """Execute with graceful fallback to single HypothesisFormulation if batch is unsupported."""
        system_prompt = self.build_system_prompt(input_data)
        user_prompt = self.build_user_prompt(input_data)

        # 1. Try ResearchHypothesisBatch
        try:
            res = self._call_client(
                client,
                system=system_prompt,
                user=user_prompt,
                response_model=ResearchHypothesisBatch,
                metadata=metadata,
                name="llm:ResearchHypothesisBatch",
            )
            if isinstance(res, ResearchHypothesisBatch):
                return res
            if isinstance(res, HypothesisFormulation):
                return ResearchHypothesisBatch(hypotheses=[res])
            if isinstance(res, dict):
                if "hypotheses" in res:
                    return ResearchHypothesisBatch.model_validate(res)
                return ResearchHypothesisBatch(
                    hypotheses=[HypothesisFormulation.model_validate(res)]
                )
        except Exception:
            pass

        # 2. Try single HypothesisFormulation fallback
        try:
            single = self._call_client(
                client,
                system=system_prompt,
                user=user_prompt,
                response_model=HypothesisFormulation,
                metadata=metadata,
                name="llm:HypothesisFormulation",
            )
            if isinstance(single, HypothesisFormulation):
                return ResearchHypothesisBatch(hypotheses=[single])
            return ResearchHypothesisBatch(
                hypotheses=[HypothesisFormulation.model_validate(single)]
            )
        except Exception as exc:
            raise RuntimeError(
                f"Hypothesis formulation failed across all schemas: {exc}"
            ) from exc
