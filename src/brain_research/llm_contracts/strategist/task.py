"""Strategist Task Implementation."""

from __future__ import annotations

from brain_research.llm_contracts.base import BaseLLMTask
from brain_research.llm_contracts.strategist.prompts import (
    build_strategist_system_prompt,
    build_strategist_user_prompt,
)
from brain_research.llm_contracts.strategist.schemas import (
    StrategistInput,
    SynthesisReflectionDecision,
)


class StrategistDecisionTask(BaseLLMTask[StrategistInput, SynthesisReflectionDecision]):
    """Executable task for quantitative strategist reflection and batch disposition."""

    task_name = "strategist_reflection_decision"
    input_schema = StrategistInput
    output_schema = SynthesisReflectionDecision
    default_temperature = 0.5
    default_max_tokens = 4096

    def build_system_prompt(self, payload: StrategistInput) -> str:
        return build_strategist_system_prompt(payload)

    def build_user_prompt(self, payload: StrategistInput) -> str:
        return build_strategist_user_prompt(payload)
