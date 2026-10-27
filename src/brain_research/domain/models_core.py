"""Models core: normalize_failure_code, utc_now, StrictModel, RunStatus and related definitions."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

from brain_research.llm_contracts.cartography import (
    DataCartographyConceptMapping as DataCartographyConceptMapping,
)
from brain_research.llm_contracts.cartography import (
    DataCartographyContract as DataCartographyContract,
)
from brain_research.llm_contracts.cartography import (
    FieldSpecification as FieldSpecification,
)
from brain_research.llm_contracts.hypothesis import (
    FalsificationMetricThreshold as FalsificationMetricThreshold,
)
from brain_research.llm_contracts.hypothesis import (
    HypothesisFormulation as HypothesisFormulation,
)
from brain_research.llm_contracts.hypothesis import (
    ResearchHypothesisBatch as ResearchHypothesisBatch,
)
from brain_research.llm_contracts.refinement import (
    AlphaRefinementResponse as AlphaRefinementResponse,
)
from brain_research.llm_contracts.refinement import (
    RefinedAlphaCandidate as RefinedAlphaCandidate,
)
from brain_research.llm_contracts.refinement import (
    SyntaxRepairResponse as SyntaxRepairResponse,
)
from brain_research.llm_contracts.strategist import (
    CandidateBatchDisposition as CandidateBatchDisposition,
)
from brain_research.llm_contracts.strategist import (
    CandidateDispositionType as CandidateDispositionType,
)
from brain_research.llm_contracts.strategist import (
    StrategicDecisionType as StrategicDecisionType,
)
from brain_research.llm_contracts.strategist import (
    StrategicDirective as StrategicDirective,
)
from brain_research.llm_contracts.strategist import (
    SynthesisReflectionDecision as SynthesisReflectionDecision,
)

FAILURE_CODE_MAX_LENGTH = 128


FAILURE_CODE_TRUNCATION_SUFFIX = "...[truncated]"


def normalize_failure_code(value: str | None) -> str | None:
    """Normalize and bound diagnostic codes at the domain boundary."""
    if value is None:
        return None
    normalized = " ".join(value.split())
    if len(normalized) <= FAILURE_CODE_MAX_LENGTH:
        return normalized
    prefix_length = FAILURE_CODE_MAX_LENGTH - len(FAILURE_CODE_TRUNCATION_SUFFIX)
    return normalized[:prefix_length] + FAILURE_CODE_TRUNCATION_SUFFIX


DEFAULT_SIMULATION_SETTINGS: dict[str, str] = {
    "region": "USA",
    "universe": "TOP3000",
    "delay": "1",
    "decay": "10",
    "neutralization": "SUBINDUSTRY",
    "truncation": "0.08",
    "instrumentType": "EQUITY",
}


SCREENING_SIMULATION_SETTINGS: dict[str, Any] = {
    "universe": "TOP1000",
    "delay": 1,
    "decay": 4,
    "neutralization": "SUBINDUSTRY",
    "truncation": 0.08,
    "lookback_years": 2,  # Rẻ hơn, nhanh hơn 60%
}


def utc_now() -> datetime:
    """Return a timezone-aware UTC timestamp."""

    return datetime.now(timezone.utc)


INFRASTRUCTURE_FAILURE_REASON = "INFRASTRUCTURE_OR_NETWORK_ERROR"


class StrictModel(BaseModel):
    """Base model that rejects undocumented fields at contract boundaries."""

    model_config = ConfigDict(extra="forbid", validate_assignment=True)


class RunStatus(StrEnum):
    RUNNING = "RUNNING"
    PAUSED = "PAUSED"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    BLOCKED = "BLOCKED"
    NEEDS_REVIEW = "NEEDS_REVIEW"
    UNKNOWN_EXTERNAL_RESULT = "UNKNOWN_EXTERNAL_RESULT"
    RATE_LIMITED = "RATE_LIMITED"
    AUTH_REQUIRED = "AUTH_REQUIRED"
    COMPLETED_WITHOUT_SUBMISSION = "COMPLETED_WITHOUT_SUBMISSION"


class ExecutionMode(StrEnum):
    SIMULATED = "SIMULATED"
    REAL = "REAL"
    UNKNOWN_EXTERNAL_RESULT = "UNKNOWN_EXTERNAL_RESULT"


class EvidenceProvenance(StrEnum):
    """Origin of metrics; proxies and synthetic values are not certification evidence."""

    AUTHORITATIVE = "AUTHORITATIVE"
    STRUCTURAL_PROXY = "STRUCTURAL_PROXY"
    SYNTHETIC = "SYNTHETIC"
    UNKNOWN = "UNKNOWN"


class FitnessMode(StrEnum):
    """Interpretation of a fitness value."""

    EMPIRICAL = "EMPIRICAL"
    STRUCTURAL_PROXY = "STRUCTURAL_PROXY"
    UNKNOWN = "UNKNOWN"


class ExternalOperationStatus(StrEnum):
    PENDING = "PENDING"
    IN_FLIGHT = "IN_FLIGHT"
    SUCCEEDED = "SUCCEEDED"
    FAILED = "FAILED"
    UNKNOWN_EXTERNAL_RESULT = "UNKNOWN_EXTERNAL_RESULT"


class CandidateStatus(StrEnum):
    GENERATED = "GENERATED"
    VALIDATED = "VALIDATED"
    STATIC_VALID = "STATIC_VALID"
    DUPLICATE = "DUPLICATE"
    SIMULATED = "SIMULATED"
    UNVERIFIED = "UNVERIFIED"
    ROBUST = "ROBUST"
    DISCOVERED = "DISCOVERED"
    PORTFOLIO_ANALYZED = "PORTFOLIO_ANALYZED"
    PORTFOLIO_SELECTED = "PORTFOLIO_SELECTED"
    EVALUATED = "EVALUATED"
    SUBMITTED = "SUBMITTED"
    NEEDS_STABILIZATION = "NEEDS_STABILIZATION"
    REJECTED_EARLY = "REJECTED_EARLY"
    REJECTED_PREFLIGHT = "REJECTED_PREFLIGHT"
    BLOCKED = "BLOCKED"
    ORPHANED = "ORPHANED"


class SubmissionStatus(StrEnum):
    PENDING = "PENDING"
    IN_FLIGHT = "IN_FLIGHT"
    SUCCEEDED = "SUCCEEDED"
    FAILED = "FAILED"
    UNKNOWN_EXTERNAL_RESULT = "UNKNOWN_EXTERNAL_RESULT"
    BLOCKED = "BLOCKED"


class RunLimits(StrictModel):
    """Server-side bounds for one graph run."""

    max_iterations: int = Field(default=1, ge=1, le=10_000)
    max_duration_seconds: int = Field(default=3_600, ge=1, le=604_800)
    max_llm_cost: float = Field(default=0.0, ge=0.0)
    max_llm_tokens: int = Field(default=20_000, ge=0, le=10_000_000)
    max_simulations: int = Field(default=1, ge=0, le=100_000)
    max_submissions: int = Field(default=0, ge=0, le=10_000)
    concurrency: int = Field(default=1, ge=1, le=100)


class PolicySnapshot(StrictModel):
    """Immutable policy input captured by a run."""

    version: str = Field(min_length=1, max_length=128)
    autonomous_submit_enabled: bool = False
    submit_contract_verified: bool = False
    browser_automation_enabled: bool = False
    enable_screening: bool = False
    limits: RunLimits = Field(default_factory=RunLimits)
    allowed_hosts: list[str] = Field(
        default_factory=lambda: ["platform.worldquantbrain.com"]
    )


class FailureContext(StrictModel):
    """Immutable diagnostic context carried across pipeline stages."""

    model_config = ConfigDict(extra="forbid", frozen=True, validate_assignment=False)

    candidate_id: str = Field(default="unknown-candidate", min_length=1, max_length=128)
    failure_code: str | None = Field(default=None, max_length=FAILURE_CODE_MAX_LENGTH)

    @field_validator("failure_code", mode="before")
    @classmethod
    def normalize_failure_code_field(cls, value: str | None) -> str | None:
        return normalize_failure_code(value)

    span_id: str | None = Field(default=None, max_length=256)
    observed_metric: float | None = None
    active_threshold: float | None = None
    signed_delta: float | None = None
    quality_flag: str | None = Field(default=None, max_length=64)
    hypothesis_id: str | None = Field(default=None, max_length=128)
    plan_id: str | None = Field(default=None, max_length=128)
    lineage_id: str | None = Field(default=None, max_length=128)
    evaluation_span_id: str | None = Field(default=None, max_length=256)
    rejection_span_id: str | None = Field(default=None, max_length=256)
    observed_metrics: dict[str, float] = Field(default_factory=dict)
    active_policy_thresholds: dict[str, float] = Field(default_factory=dict)
    signed_deltas: dict[str, float] = Field(default_factory=dict)
    quality_flags: tuple[str, ...] = ()
    prior_feedback_available: bool = False


class AuditEvent(StrictModel):
    """Append-only event emitted for every graph node/external operation."""

    event_id: str = Field(min_length=1, max_length=128)
    run_id: str = Field(min_length=1, max_length=128)
    node: str = Field(min_length=1, max_length=128)
    event_type: str = Field(min_length=1, max_length=128)
    payload: dict[str, Any] = Field(default_factory=dict)
    occurred_at: datetime = Field(default_factory=utc_now)
