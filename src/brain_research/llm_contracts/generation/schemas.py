"""Schemas for the Alpha Formula Generation LLM Task (ADR-197)."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import Annotated, Any, Literal

from pydantic import BaseModel, BeforeValidator, Field, model_validator

from brain_research.llm_contracts.base import StrictContractModel
from brain_research.llm_contracts.cartography.schemas import FieldSpecification
from brain_research.llm_contracts.constraints import (
    ExpressionConstraints,
    PolicyRequirements,
)


def _known_keys_only(model: type[BaseModel], data: Any) -> Any:
    """Drop keys the contract does not define: extra LLM commentary must not void a batch."""
    if isinstance(data, dict):
        return {key: value for key, value in data.items() if key in model.model_fields}
    return data


def _bounded_text(limit: int) -> Callable[[Any], Any]:
    """Coerce non-semantic text fields (echoed ids, statement) to a bounded string."""

    def coerce(value: Any) -> Any:
        if value is None:
            return None
        return (value if isinstance(value, str) else str(value))[:limit]

    return coerce


class GeneratedCandidate(StrictContractModel):
    """Single candidate expression with associated metadata."""

    expression: str
    rationale: str = ""
    matched_proxies: list[str] = Field(default_factory=list)
    unmatched_proxies: list[str] = Field(default_factory=list)

    @model_validator(mode="before")
    @classmethod
    def _ignore_unknown_keys(cls, data: Any) -> Any:
        return _known_keys_only(cls, data)


class GeneratedAlphaBatch(StrictContractModel):
    """Bounded LLM batch whose identity must match the formulation context.

    The provider-facing schema stays strict; parsing tolerates variance that carries no
    meaning (unknown keys, overlong or mistyped echoes) and rejects what is unusable
    (no candidate expression). Echoed ids are rebound to the authoritative context values
    downstream, so they must never be able to void a batch.
    """

    hypothesis: Annotated[
        str, BeforeValidator(_bounded_text(1024)), Field(default="", max_length=1024)
    ]
    candidates: list[GeneratedCandidate] = Field(min_length=1, max_length=16)
    hypothesis_id: Annotated[
        str | None,
        BeforeValidator(_bounded_text(128)),
        Field(default=None, max_length=128),
    ]
    lineage_id: Annotated[
        str | None,
        BeforeValidator(_bounded_text(128)),
        Field(default=None, max_length=128),
    ]
    context_snapshot_hash: Annotated[
        str | None,
        BeforeValidator(_bounded_text(64)),
        Field(default=None, max_length=64),
    ]

    @model_validator(mode="before")
    @classmethod
    def _ignore_unknown_keys(cls, data: Any) -> Any:
        return _known_keys_only(cls, data)

    @property
    def expressions(self) -> list[str]:
        """Candidate expression strings, in generation order."""
        return [c.expression for c in self.candidates if c.expression.strip()]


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
