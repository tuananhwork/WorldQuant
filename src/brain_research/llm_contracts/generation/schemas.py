"""Schemas for the Alpha Formula Generation LLM Task (ADR-197)."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any, Literal

from pydantic import Field, model_validator

from brain_research.llm_contracts.base import StrictContractModel
from brain_research.llm_contracts.cartography.schemas import FieldSpecification
from brain_research.llm_contracts.constraints import (
    ExpressionConstraints,
    PolicyRequirements,
)


class GeneratedCandidate(StrictContractModel):
    """Single candidate expression with associated metadata."""

    expression: str
    rationale: str = ""
    matched_proxies: list[str] = Field(default_factory=list)
    unmatched_proxies: list[str] = Field(default_factory=list)
    intended_datafields: list[str] = Field(default_factory=list)
    score: float = 0.0


class GeneratedAlphaBatch(StrictContractModel):
    """Bounded LLM batch whose identity must match the formulation context."""

    hypothesis: str = Field(min_length=1, max_length=1024)
    expressions: list[str] = Field(default_factory=list, max_length=16)
    candidates: list[GeneratedCandidate] = Field(default_factory=list)
    rationale: str | list[str] | None = Field(default=None)
    hypothesis_id: str | None = Field(default=None, max_length=128)
    lineage_id: str | None = Field(default=None, max_length=128)
    context_snapshot_hash: str | None = Field(default=None, max_length=64)

    @model_validator(mode="before")
    @classmethod
    def sync_expressions_and_candidates(cls, data: Any) -> Any:
        if isinstance(data, dict):
            if (
                "candidates" in data
                and isinstance(data["candidates"], list)
                and data["candidates"]
            ):
                if not data.get("expressions"):
                    data["expressions"] = [
                        c.get("expression")
                        if isinstance(c, dict)
                        else getattr(c, "expression", "")
                        for c in data["candidates"]
                        if (isinstance(c, dict) and c.get("expression"))
                        or getattr(c, "expression", None)
                    ]
            elif (
                "expressions" in data
                and isinstance(data["expressions"], list)
                and data["expressions"]
            ):
                if not data.get("candidates"):
                    data["candidates"] = [
                        {"expression": str(e).strip()}
                        for e in data["expressions"]
                        if str(e).strip()
                    ]
        return data

    @classmethod
    def model_json_schema(cls, *args: Any, **kwargs: Any) -> dict[str, Any]:
        """Drop redundant expressions array from LLM schema to save ~40% output tokens."""
        schema = super().model_json_schema(*args, **kwargs)
        if "properties" in schema and "expressions" in schema["properties"]:
            schema["properties"].pop("expressions", None)
        if (
            "required" in schema
            and isinstance(schema["required"], list)
            and "expressions" in schema["required"]
        ):
            schema["required"].remove("expressions")
        return schema


class AlphaGenerationInput(StrictContractModel):
    """Strict input contract for Alpha Formula Generation."""

    hypothesis_statement: str
    hypothesis_id: str | None = None
    expected_direction: Literal["POSITIVE", "NEGATIVE", "NEUTRAL"] = "POSITIVE"
    candidate_fields: list[str] = Field(default_factory=list)
    concept_mappings: dict[str, list[str]] = Field(default_factory=dict)
    allowed_operators: list[str] = Field(default_factory=list)
    grouping_fields: list[str] = Field(default_factory=list)
    field_specifications: dict[str, FieldSpecification] = Field(default_factory=dict)
    target_universe: str = "TOP3000"
    target_region: str = "USA"
    market_delay: int = 1
    prior_experiments: Sequence[Any] = Field(default_factory=list)
    reflection_directives: list[str] = Field(default_factory=list)
    lineage_id: str | None = None
    context_snapshot_hash: str | None = None
    packet_id: str | None = None
    system_prompt: str | None = None
    policy: PolicyRequirements | None = None
    expression_constraints: ExpressionConstraints = Field(
        default_factory=ExpressionConstraints
    )
    max_candidates: int = Field(default=4, ge=1, le=16)
    operator_categories: list[str] = Field(default_factory=list)
    field_categories: list[str] = Field(default_factory=list)
    research_context: str = ""
    user_prompt: str | None = None
    prompt_metadata: dict[str, Any] = Field(default_factory=dict)
    effective_temperature: float = 0.7
