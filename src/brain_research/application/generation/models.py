"""Data models, DTOs, and exception types for alpha candidate generation."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import Field

from brain_research.domain.models import AlphaCandidate
from brain_research.domain.models_core import StrictModel
from brain_research.domain.models_research import ExpressionCoverage
from brain_research.llm_contracts.base import StrictContractModel
from brain_research.llm_contracts.generation import (
    GeneratedAlphaBatch as GeneratedAlphaBatch,
)


class CompatibleFieldList(list[str]):
    """List of selected field names annotated with semantic compatibility gate results."""

    def __init__(
        self,
        iterable: Any = (),
        *,
        compatibility: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(iterable)
        self.compatibility: dict[str, Any] = compatibility or {}
        self.compatibility_score: float = float(
            self.compatibility.get("compatibility_score", 1.0)
        )
        self.is_supported: bool = bool(self.compatibility.get("is_supported", True))
        self.matched_proxies: list[str] = list(
            self.compatibility.get("matched_proxies", [])
        )
        self.unmatched_proxies: list[str] = list(
            self.compatibility.get("unmatched_proxies", [])
        )
        self.telemetry: dict[str, Any] = dict(self.compatibility)


class GenerationResult(StrictModel):
    """Compiled candidates plus model/prompt lineage."""

    prompt_version: str
    prompt_hash: str = Field(min_length=64, max_length=64)
    model_name: str
    generated_at: datetime
    candidates: list[AlphaCandidate] = Field(default_factory=list)
    rejected_expressions: list[str] = Field(default_factory=list)
    usage: dict[str, float] = Field(default_factory=dict)
    selected_prompt_fields: list[str] = Field(default_factory=list)
    required_intent_fields: list[str] = Field(default_factory=list)
    allocation_candidate_fields: list[str] = Field(default_factory=list)
    unresolved_allocation_fields: list[str] = Field(default_factory=list)
    allocation_diagnostics: list[dict[str, str]] = Field(
        default_factory=list, max_length=8
    )
    authoritative_scope_fields: list[str] = Field(default_factory=list)
    regular_inputs_only: bool = True
    excluded_field_names: list[str] = Field(default_factory=list)
    incompatible_required_intent_fields: list[str] = Field(default_factory=list)
    rejection_reasons: dict[str, int] = Field(default_factory=dict)
    rejection_diagnostics: list[dict[str, str]] = Field(
        default_factory=list, max_length=8
    )
    historical_exclusion_count: int = Field(default=0, ge=0)
    compatibility_score: float | None = None
    is_supported: bool | None = None
    expression_coverage: ExpressionCoverage | None = None


class GenerationRequest(StrictContractModel):
    """Immutable DTO encapsulating all generation inputs and constraints (ADR-211)."""

    packet: Any
    mode: str = "exploration"
    parent_candidate: Any | None = None
    mutation_targets: list[str] | None = None
    ast_distance_constraints: tuple[float, float] | None = None
    prior_experiments: list[Any] | None = None
    cartography: Any | None = None
    known_correlations: list[dict[str, Any]] | list[Any] | Any | None = None
    memory: Any | None = None
    topic: str | None = None
    regime: str | None = None
    policy: Any | None = None
    excluded_expressions: list[str] | None = None
    temperature: float | None = None
    reflection_directives: list[str] | None = None
    diagnostic_culprits: list[str] | None = None
    negative_constraints: str | list[str] | None = None
    excluded_field_names: list[str] | set[str] | None = None
    failure_context: Any | None = None
    region: str = "USA"
    delay: int = 1
    universe: str = "TOP3000"
    target_keywords: list[str] | None = None
    target_categories: list[str] | None = None
    allocation_contract: dict[str, Any] | None = None
    simulation_settings: dict[str, Any] | None = None
    canonical_hypothesis_card: Any | None = None
    field_intent_map: Any | None = None
    pipeline_v2_mode: str = "exploration"
    quarantined_fields: list[str] | None = None
    selected_prompt_fields: list[str] | None = None
    force_subspace: str | None = None
    expected_direction: str | None = None
    concept_mappings: dict[str, list[str]] | None = None


class CatalogContextUnsupportedError(ValueError):
    """Raised when the scoped catalog cannot support the requested hypothesis."""


class GenerationScopeUnsupportedError(CatalogContextUnsupportedError):
    """Raised before provider access when regular generation has no valid scope."""

    def __init__(
        self,
        message: str,
        *,
        incompatible_required_intent_fields: list[str] | None = None,
        unresolved_allocation_fields: list[str] | None = None,
        allocation_diagnostics: list[dict[str, str]] | None = None,
    ) -> None:
        super().__init__(message)
        self.incompatible_required_intent_fields = list(
            incompatible_required_intent_fields or []
        )
        self.unresolved_allocation_fields = list(unresolved_allocation_fields or [])
        self.allocation_diagnostics = list(allocation_diagnostics or [])[:8]
