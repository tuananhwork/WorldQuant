"""Data models, DTOs, and exception types for alpha candidate generation."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import Field

from brain_research.domain.models import AlphaCandidate, ExpressionCoverage, StrictModel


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


class GeneratedAlphaBatch(StrictModel):
    """Bounded LLM batch whose identity must match the formulation context."""

    hypothesis: str = Field(min_length=1, max_length=8_192)
    expressions: list[str] = Field(min_length=1, max_length=32)
    rationale: list[str] = Field(default_factory=list, max_length=32)
    hypothesis_id: str | None = Field(default=None, max_length=128)
    lineage_id: str | None = Field(default=None, max_length=128)
    context_snapshot_hash: str | None = Field(
        default=None, min_length=64, max_length=64
    )


class GenerationResult(StrictModel):
    """Compiled candidates plus model/prompt lineage."""

    prompt_version: str
    prompt_hash: str = Field(min_length=64, max_length=64)
    model_name: str
    generated_at: datetime
    candidates: list[AlphaCandidate] = Field(default_factory=list)
    rejected_expressions: list[str] = Field(default_factory=list)
    usage: dict[str, float] = Field(default_factory=dict)
    fallback_telemetry: dict[str, Any] = Field(default_factory=dict)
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

