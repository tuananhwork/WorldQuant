"""Refinement and Syntax Repair Tasks Implementation."""

from __future__ import annotations

import re
from decimal import Decimal
from typing import Any

from brain_research.llm_contracts.base import BaseLLMTask, LLMClientProtocol
from brain_research.llm_contracts.refinement.prompts import (
    build_refinement_system_prompt,
    build_refinement_user_prompt,
    build_syntax_repair_system_prompt,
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
    # Bounds runaway repetitive replies; a reply truncated here is retried with a larger budget.
    default_max_tokens = 8192

    def build_system_prompt(self, payload: RefinementInput) -> str:
        delay = str(payload.simulation_settings.get("delay", "")).strip()
        return build_refinement_system_prompt(
            payload.policy,
            payload.expression_constraints,
            int(delay) if delay.isdigit() else None,
        )

    def build_user_prompt(self, payload: RefinementInput) -> str:
        return build_refinement_user_prompt(payload)


class SyntaxRepairTask(BaseLLMTask[SyntaxRepairInput, SyntaxRepairResponse]):
    """Task for repairing invalid FASTEXPR AST syntax."""

    task_name = "SyntaxRepairResponse"
    input_schema = SyntaxRepairInput
    output_schema = SyntaxRepairResponse
    default_temperature = 0.2
    default_max_tokens = 2048
    # A repair returns one short expression; waiting longer than this only delays a retry.
    default_timeout_seconds = 60.0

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
            client,
            input_data,
            temperature=temperature,
            max_tokens=max_tokens,
            metadata=metadata,
            strict_schema=strict_schema,
        )
        _validate_syntax_repair_boundary(
            input_data.broken_expression,
            result.expression,
            syntax_error_message=input_data.syntax_error_message,
            hints=input_data.repair_hints or [],
        )
        return result

    def build_system_prompt(self, payload: SyntaxRepairInput) -> str:
        return build_syntax_repair_system_prompt()

    def build_user_prompt(self, payload: SyntaxRepairInput) -> str:
        return build_syntax_repair_user_prompt(payload)


def _validate_syntax_repair_boundary(
    broken: str,
    repaired: str,
    *,
    syntax_error_message: str = "",
    hints: list[str] | None = None,
) -> None:
    """Validate that syntax repair does not redesign economic formulas.

    Permits grammar fixes, arity corrections (e.g. adding missing group fields
    or trimming illegal extra arguments), keyword argument stripping, and
    denominator safeguarding (e.g. wrapping denominators with add/abs/max/eps).
    Rejects field substitutions, operand inversions, operator swaps, and
    unauthorized numeric parameter/weight adjustments.
    """
    group_fields = {"subindustry", "industry", "sector", "market"}
    hints = hints or []
    err_text = f"{syntax_error_message} {' '.join(hints)}".lower()
    is_arity_error = (
        "arity" in err_text or "argument" in err_text or "winsorize" in err_text
    )

    # Extract non-group financial field names in order
    def _extract_ordered_fields(expr: str) -> list[str]:
        tokens = re.findall(r"[A-Za-z_][A-Za-z0-9_]*|[^\s]", expr)
        fields: list[str] = []
        for i, t in enumerate(tokens):
            if not re.match(r"^[A-Za-z_][A-Za-z0-9_]*$", t):
                continue
            following = tokens[i + 1] if i + 1 < len(tokens) else None
            if following in {"(", "="}:
                continue
            if t.lower() not in group_fields:
                fields.append(t.lower())
        return fields

    broken_fields = _extract_ordered_fields(broken)
    repaired_fields = _extract_ordered_fields(repaired)

    # 1. Non-group economic data dependencies must be preserved in order
    if broken_fields != repaired_fields:
        raise ValueError(
            "Syntax repair requires semantic redesign; return to the modeler"
        )

    # 2. Extract numeric parameters
    def _extract_numbers(expr: str) -> list[Decimal]:
        nums = re.findall(r"(?<!\w)-?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?", expr)
        return [Decimal(n).normalize() for n in nums]

    broken_nums = _extract_numbers(broken)
    repaired_nums = _extract_numbers(repaired)

    if broken_nums:
        for num in broken_nums:
            if num not in repaired_nums:
                if not is_arity_error:
                    raise ValueError(
                        "Syntax repair requires semantic redesign; return to the modeler"
                    )

    # 3. Detect unauthorized operator substitutions on simple binary formulas
    broken_ops = re.findall(r"([A-Za-z_][A-Za-z0-9_]*)\s*\(", broken)
    repaired_ops = re.findall(r"([A-Za-z_][A-Za-z0-9_]*)\s*\(", repaired)
    if broken_ops and repaired_ops:
        b_root = broken_ops[0].lower()
        r_root = repaired_ops[0].lower()
        if (
            b_root in {"divide", "multiply", "add", "subtract"}
            and r_root in {"divide", "multiply", "add", "subtract"}
            and b_root != r_root
        ):
            raise ValueError(
                "Syntax repair requires semantic redesign; return to the modeler"
            )
