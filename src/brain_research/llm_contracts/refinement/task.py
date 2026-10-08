"""Refinement and Syntax Repair Tasks Implementation."""

from __future__ import annotations

from brain_research.llm_contracts.base import BaseLLMTask
from brain_research.llm_contracts.refinement.prompts import (
    REFINEMENT_SYSTEM_PROMPT,
    SYNTAX_REPAIR_SYSTEM_PROMPT,
    build_refinement_user_prompt,
    build_syntax_repair_user_prompt,
)
from brain_research.llm_contracts.refinement.schemas import (
    AlphaRefinementResponse,
    RefinementInput,
    SyntaxRepairInput,
    SyntaxRepairResponse,
)


class AlphaRefinementTask(BaseLLMTask[RefinementInput, AlphaRefinementResponse]):
    """Task for mutating and refining alpha expressions based on simulation feedback."""

    task_name = "AlphaRefinementResponse"
    input_schema = RefinementInput
    output_schema = AlphaRefinementResponse
    default_temperature = 0.5

    def build_system_prompt(self, payload: RefinementInput) -> str:
        return REFINEMENT_SYSTEM_PROMPT

    def build_user_prompt(self, payload: RefinementInput) -> str:
        return build_refinement_user_prompt(payload)


class SyntaxRepairTask(BaseLLMTask[SyntaxRepairInput, SyntaxRepairResponse]):
    """Task for repairing invalid FASTEXPR AST syntax."""

    task_name = "SyntaxRepairResponse"
    input_schema = SyntaxRepairInput
    output_schema = SyntaxRepairResponse
    default_temperature = 0.2

    def build_system_prompt(self, payload: SyntaxRepairInput) -> str:
        return SYNTAX_REPAIR_SYSTEM_PROMPT

    def build_user_prompt(self, payload: SyntaxRepairInput) -> str:
        return build_syntax_repair_user_prompt(payload)
