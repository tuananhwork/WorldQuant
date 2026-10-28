"""Executable task: ground economic intents onto catalog datafields."""

from __future__ import annotations

from brain_research.llm_contracts.base import BaseLLMTask
from brain_research.llm_contracts.intent_grounding.prompts import (
    INTENT_GROUNDING_SYSTEM_PROMPT,
    build_intent_grounding_user_prompt,
)
from brain_research.llm_contracts.intent_grounding.schemas import (
    IntentGroundingInput,
    IntentGroundingOutput,
)


class IntentGroundingTask(BaseLLMTask[IntentGroundingInput, IntentGroundingOutput]):
    """Single-turn structured task selecting catalog fields for each intent."""

    task_name = "IntentGrounding"
    input_schema = IntentGroundingInput
    output_schema = IntentGroundingOutput
    default_temperature = 0.1
    default_max_tokens = 4096

    def build_system_prompt(self, payload: IntentGroundingInput) -> str:
        return INTENT_GROUNDING_SYSTEM_PROMPT

    def build_user_prompt(self, payload: IntentGroundingInput) -> str:
        return build_intent_grounding_user_prompt(payload)
