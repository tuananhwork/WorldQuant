"""Refinement and Syntax Repair Tasks Implementation."""

from __future__ import annotations

import re
from collections import Counter
from decimal import Decimal
from typing import Any

from brain_research.llm_contracts.base import BaseLLMTask, LLMClientProtocol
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

    def execute(
        self,
        client: LLMClientProtocol,
        input_data: SyntaxRepairInput,
        *,
        temperature: float | None = None,
        max_tokens: int | None = None,
        metadata: dict[str, Any] | None = None,
        strict_schema: bool = True,
    ) -> SyntaxRepairResponse:
        result = super().execute(
            client, input_data, temperature=temperature, max_tokens=max_tokens,
            metadata=metadata, strict_schema=strict_schema,
        )
        if _economic_operands(input_data.broken_expression) != _economic_operands(result.expression):
            raise ValueError("Syntax repair requires semantic redesign; return to the modeler")
        return result

    def build_system_prompt(self, payload: SyntaxRepairInput) -> str:
        return SYNTAX_REPAIR_SYSTEM_PROMPT

    def build_user_prompt(self, payload: SyntaxRepairInput) -> str:
        return build_syntax_repair_user_prompt(payload)


def _economic_operands(expression: str) -> Counter[str]:
    """Conservative repair boundary, not a proof of semantic equivalence.

    Ignore call/keyword names to permit positional grammar repairs, but never
    silently add/remove fields or numeric parameters, including signed weights.
    """
    tokens = re.findall(r"[A-Za-z_][A-Za-z_0-9]*|(?<![\w.])-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?|[(),=]", expression)
    operands: Counter[str] = Counter()
    for index, token in enumerate(tokens):
        if token in {"(", ")", ",", "="}:
            continue
        following = tokens[index + 1] if index + 1 < len(tokens) else None
        if following in {"(", "="}:
            continue
        operands[str(Decimal(token).normalize()) if re.match(r"-?\d", token) else token] += 1
    return operands
