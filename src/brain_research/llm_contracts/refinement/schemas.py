"""Schemas for the Modeler Refinement and Syntax Repair Tasks (ADR-197)."""

from __future__ import annotations

from typing import Any

from pydantic import Field, model_validator

from brain_research.llm_contracts.base import StrictContractModel
from brain_research.llm_contracts.constraints import (
    ExpressionConstraints,
    PolicyRequirements,
)


class RefinedAlphaCandidate(StrictContractModel):
    """Single candidate expression produced by the LLM Alpha Refiner."""

    expression: str = Field(min_length=1, max_length=16_384)
    rationale: str = Field(default="", max_length=4096)
    intended_improvements: list[str] = Field(default_factory=list)


class AlphaRefinementResponse(StrictContractModel):
    """Structured response contract for pure-LLM alpha formula refinement."""

    refined_candidates: list[RefinedAlphaCandidate] = Field(
        default_factory=list, max_length=12
    )


class SyntaxRepairResponse(StrictContractModel):
    """Minimal schema for deterministic AST syntax repair."""

    expression: str = Field(min_length=1, max_length=2048)

    @model_validator(mode="before")
    @classmethod
    def _extract_from_candidate(cls, data: Any) -> Any:
        if isinstance(data, dict):
            if "expression" not in data and "refined_candidates" in data:
                cands = data.get("refined_candidates") or []
                if cands and isinstance(cands[0], dict) and "expression" in cands[0]:
                    return {"expression": cands[0]["expression"]}
        elif hasattr(data, "refined_candidates"):
            cands = getattr(data, "refined_candidates", []) or []
            if cands and hasattr(cands[0], "expression"):
                return {"expression": getattr(cands[0], "expression", "")}
        return data


class RefinementInput(StrictContractModel):
    """Strict input contract for the Alpha Refinement Task."""

    candidate_id: str
    expression: str
    hypothesis_id: str | None = None
    hypothesis_statement: str | None = None
    factor_category: str | None = None
    directive: str = ""
    forbidden_motifs: list[str] = Field(default_factory=list)
    operator_signatures: dict[str, str] = Field(default_factory=dict)
    field_cadences: dict[str, str] = Field(default_factory=dict)
    simulation_scorecard: dict[str, Any] = Field(default_factory=dict)
    simulation_settings: dict[str, Any] = Field(default_factory=dict)
    failed_checks_and_cues: list[Any] = Field(default_factory=list)
    negative_memory_prior_variants: list[str] = Field(default_factory=list)
    allowed_operators: list[str] = Field(default_factory=list)
    thematic_fields: list[str] = Field(default_factory=list)
    grouping_fields: list[str] = Field(default_factory=list)
    differential_contrast: dict[str, Any] | None = None
    policy: PolicyRequirements | None = None
    expression_constraints: ExpressionConstraints = Field(
        default_factory=ExpressionConstraints
    )


class SyntaxRepairInput(StrictContractModel):
    """Strict input contract for the FASTEXPR Syntax Repair Task."""

    broken_expression: str
    syntax_error_message: str
    repair_hints: list[str] = Field(default_factory=list)
    allowed_operators: list[str] = Field(default_factory=list)
