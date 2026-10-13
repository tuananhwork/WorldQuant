"""Schemas for the Alpha Formula Generation LLM Task (ADR-197)."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from pydantic import Field

from brain_research.llm_contracts.base import StrictContractModel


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
    rationale: str | None = Field(default=None, max_length=2048)
    hypothesis_id: str | None = Field(default=None, max_length=128)
    lineage_id: str | None = Field(default=None, max_length=128)
    context_snapshot_hash: str | None = Field(
        default=None, max_length=64
    )


class AlphaGenerationInput(StrictContractModel):
    """Strict input contract for Alpha Formula Generation."""

    hypothesis_statement: str
    hypothesis_id: str | None = None
    candidate_fields: list[str] = Field(default_factory=list)
    allowed_operators: list[str] = Field(default_factory=list)
    grouping_fields: list[str] = Field(default_factory=list)
    field_specifications: dict[str, Any] = Field(default_factory=dict)
    target_universe: str = "TOP3000"
    target_region: str = "USA"
    market_delay: int = 1
    prior_experiments: Sequence[Any] = Field(default_factory=list)
    reflection_directives: list[str] = Field(default_factory=list)
    lineage_id: str | None = None
    context_snapshot_hash: str | None = None
    packet_id: str | None = None
    system_prompt: str | None = None
    user_prompt: str | None = None
    prompt_metadata: dict[str, Any] = Field(default_factory=dict)
    effective_temperature: float = 0.7
