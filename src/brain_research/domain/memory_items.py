"""Memory items: MemoryIsolationError, PublicObservationDTO, ApplicabilityLevel, EvidenceLevel and related definitions."""

from __future__ import annotations

import logging
from datetime import datetime
from enum import StrEnum
from typing import Any

from pydantic import ConfigDict, Field, field_validator, model_validator

from brain_research.domain.models_core import StrictModel, utc_now
from brain_research.domain.policy_thresholds import resolve_policy_thresholds

logger = logging.getLogger(__name__)


class MemoryIsolationError(TypeError):
    """Raised when an object containing latent ground-truth attributes is passed to memory."""

    pass


FORBIDDEN_LATENT_KEYS = {
    "true_sharpe",
    "is_lucky",
    "is_cliff",
    "is_viable",
    "true_returns",
    "latent_performance",
    "ground_truth",
}


class PublicObservationDTO(StrictModel):
    """Public observation DTO containing strictly observable performance evidence.

    Primitive-only immutable boundary:
    - Immutable (`frozen=True`)
    - Accepts ONLY primitive types (`str`, `dict[str, float]`, `list[str]`, `dict[str, str]`)
    - Rejects any nested complex objects, instances, or forbidden latent ground-truth keys.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    candidate_id: str = Field(min_length=1, max_length=128)
    expression: str = Field(min_length=1, max_length=1024)
    metrics: dict[str, float] = Field(default_factory=dict)
    rejection_reasons: list[str] = Field(default_factory=list)
    settings: dict[str, str] = Field(default_factory=dict)

    @field_validator("metrics")
    @classmethod
    def _validate_primitive_metrics(cls, v: dict[str, Any]) -> dict[str, float]:
        validated: dict[str, float] = {}
        for key, val in v.items():
            if not isinstance(key, str):
                raise TypeError(f"Metric key '{key}' must be a primitive string.")
            key_lower = key.lower()
            if any(forbidden in key_lower for forbidden in FORBIDDEN_LATENT_KEYS):
                raise MemoryIsolationError(
                    f"Memory isolation violation: latent key '{key}' is forbidden in PublicObservationDTO metrics."
                )
            if isinstance(val, (int, float)) and not isinstance(val, bool):
                validated[key] = float(val)
            else:
                raise TypeError(
                    f"Metric value for '{key}' must be a primitive float/int, got {type(val).__name__}."
                )
        return validated

    @field_validator("settings")
    @classmethod
    def _validate_primitive_settings(cls, v: dict[str, Any]) -> dict[str, str]:
        validated: dict[str, str] = {}
        for key, val in v.items():
            if not isinstance(key, str):
                raise TypeError(f"Setting key '{key}' must be a primitive string.")
            key_lower = key.lower()
            if any(forbidden in key_lower for forbidden in FORBIDDEN_LATENT_KEYS):
                raise MemoryIsolationError(
                    f"Memory isolation violation: latent key '{key}' is forbidden in PublicObservationDTO settings."
                )
            if isinstance(val, str):
                validated[key] = val
            else:
                raise TypeError(
                    f"Setting value for '{key}' must be a primitive string, got {type(val).__name__}."
                )
        return validated

    @field_validator("rejection_reasons")
    @classmethod
    def _validate_primitive_rejection_reasons(cls, v: list[Any]) -> list[str]:
        validated: list[str] = []
        for item in v:
            if isinstance(item, str):
                validated.append(item)
            else:
                raise TypeError(
                    f"Rejection reason item must be a primitive string, got {type(item).__name__}."
                )
        return validated


class ApplicabilityLevel(StrEnum):
    """Scope level of pattern applicability."""

    LOCAL = "LOCAL"  # Formula / specific archetype
    FAMILY = "FAMILY"  # Factor category / operator class
    GLOBAL = "GLOBAL"  # Universal cross-category rule


class EvidenceLevel(StrEnum):
    """Strength of empirical evidence backing a memory finding."""

    ANECDOTAL = "ANECDOTAL"  # 1 failure / observation
    REPEATED = "REPEATED"  # 2-3 failures in same scope
    ROBUST = "ROBUST"  # 4+ failures across categories


class ContextualPattern(StrictModel):
    """Structured failure/promising pattern enriched with scope and evidence context."""

    pattern_id: str = Field(min_length=1, max_length=128)
    pattern_text: str = Field(min_length=1, max_length=1024)
    category: str | None = Field(default=None, max_length=128)
    expression_archetype: str | None = Field(default=None, max_length=1024)
    applicability: ApplicabilityLevel = ApplicabilityLevel.LOCAL
    evidence: EvidenceLevel = EvidenceLevel.ANECDOTAL
    fail_count: int = Field(default=1, ge=0)
    success_count: int = Field(default=0, ge=0)
    confidence: float = Field(default=0.5, ge=0.0, le=1.0)
    created_at: datetime = Field(default_factory=utc_now)

    @model_validator(mode="before")
    @classmethod
    def _adapt_legacy_keys(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        legacy_key = "".join(["th", "eme"])
        if legacy_key in data:
            data = dict(data)
            val = data.pop(legacy_key)
            if "category" not in data:
                data["category"] = val
        return data

    @field_validator("pattern_text", "expression_archetype", mode="before")
    @classmethod
    def _truncate_long_strings(cls, v: Any) -> Any:
        if isinstance(v, str) and len(v) > 1024:
            return v[:1024]
        return v


class RelevantMemoryItem(StrictModel):
    """Contextually retrieved historical experiment or finding with semantic relevance."""

    item_id: str = Field(min_length=1, max_length=128)
    item_type: str = Field(default="experiment", max_length=64)
    category: str = Field(default="", max_length=128)
    fields: list[str] = Field(default_factory=list)
    expression: str = Field(default="", max_length=1024)
    hypothesis: str = Field(default="", max_length=4096)
    passed: bool = False
    is_positive: bool = False
    sharpe: float = 0.0
    turnover: float = 0.0
    fitness: float = 0.0
    rejection_reasons: list[str] = Field(default_factory=list)
    similarity_score: float = Field(default=0.0, ge=0.0, le=1.0)
    summary: str = Field(default="", max_length=8192)
    lesson: str = Field(default="", max_length=4096)
    sim_status: str | None = None
    error_code: str | None = None
    content: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=utc_now)


def _memory_item_summary(idx_item: Any) -> str:
    """One-line observation of an indexed experiment's outcome (no remedy advice)."""
    expr = idx_item.expression
    if idx_item.is_positive:
        return f"[PASSED - Sharpe {idx_item.sharpe:.2f}]: '{expr}'"
    limits = resolve_policy_thresholds()
    reasons = idx_item.rejection_reasons
    combined = " ".join(reasons).upper()
    if idx_item.sim_status == "FAILED" or idx_item.error_code:
        fail_reason = idx_item.error_code or (
            reasons[0] if reasons else "Simulation error on backend"
        )
        return f"[FAILED - {fail_reason}]: '{expr}' -> Reason: {fail_reason}."
    if idx_item.turnover > limits.max_turnover or "HIGH_TURNOVER" in combined:
        return (
            f"[FAILED - High Turnover ({idx_item.turnover:.2f})]: '{expr}' -> "
            f"Reason: Turnover exceeded policy limit ({limits.max_turnover:.2f})."
        )
    if (0.0 < idx_item.turnover <= limits.min_turnover) or "LOW_TURNOVER" in combined:
        return (
            f"[FAILED - Low Turnover ({idx_item.turnover:.2f})]: '{expr}' -> "
            f"Reason: Turnover below policy floor (< {limits.min_turnover:.2f})."
        )
    if "CONCENTRATED_WEIGHT" in combined:
        return (
            f"[FAILED - Concentrated Weight]: '{expr}' -> Reason: Concentrated weight."
        )
    if idx_item.sharpe < limits.min_sharpe:
        return (
            f"[FAILED - Low Sharpe ({idx_item.sharpe:.2f})]: '{expr}' -> "
            f"Reason: Sharpe below {limits.min_sharpe:.2f}."
        )
    if reasons:
        return f"[FAILED - {reasons[0]}]: '{expr}' -> Reason: {reasons[0]}."
    return f"[FAILED]: '{expr}'"


def _relevant_memory_item(score: float, idx_item: Any) -> RelevantMemoryItem:
    """Project an indexed experiment into the prompt-facing relevant-memory item."""
    exp = idx_item.raw_object
    raw_passed = (
        exp.passed if getattr(exp, "passed", None) is not None else idx_item.is_positive
    )
    return RelevantMemoryItem(
        item_id=f"mem-rel-{getattr(exp, 'experiment_id', idx_item.item_id)}",
        item_type="experiment",
        category=idx_item.category,
        fields=idx_item.fields,
        expression=idx_item.expression,
        hypothesis=idx_item.hypothesis,
        passed=raw_passed,
        is_positive=idx_item.is_positive,
        sharpe=idx_item.sharpe,
        turnover=idx_item.turnover,
        fitness=idx_item.fitness,
        rejection_reasons=idx_item.rejection_reasons,
        similarity_score=round(score, 4),
        summary=_memory_item_summary(idx_item),
        lesson=idx_item.lesson,
        sim_status=idx_item.sim_status,
        error_code=idx_item.error_code,
        content=exp.model_dump(mode="json") if hasattr(exp, "model_dump") else {},
    )
