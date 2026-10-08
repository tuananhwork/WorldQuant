"""Schemas for the Alpha Formula Generation LLM Task (ADR-197)."""

from __future__ import annotations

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
    expressions: list[str] = Field(min_length=1, max_length=16)
    rationale: Any = None
    hypothesis_id: str | None = Field(default=None, max_length=128)
    lineage_id: str | None = Field(default=None, max_length=128)
    context_snapshot_hash: str | None = Field(
        default=None, min_length=64, max_length=64
    )


class AlphaGenerationInput(StrictContractModel):
    """Strict input contract for Alpha Formula Generation."""

    hypothesis_statement: str
    hypothesis_id: str
    lineage_id: str
    context_snapshot_hash: str
    packet_id: str
    system_prompt: str
    user_prompt: str
    prompt_metadata: dict[str, Any] = Field(default_factory=dict)
    effective_temperature: float = 0.7
