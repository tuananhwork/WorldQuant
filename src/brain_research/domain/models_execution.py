"""Models execution: SimulationRequest, normalize_metric_sets, SimulationResult, ExternalOperation and related definitions."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from math import isfinite
from typing import Any

from pydantic import Field, field_validator, model_validator
from typing_extensions import Self

from brain_research.domain.models_core import (
    CandidateStatus,
    EvidenceProvenance,
    ExecutionMode,
    ExternalOperationStatus,
    FailureContext,
    FitnessMode,
    StrictModel,
    SubmissionStatus,
    utc_now,
)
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


class SimulationRequest(StrictModel):
    """Browser simulation input; it contains no credentials or cookies."""

    operation_key: str = Field(min_length=1, max_length=256)
    candidate_id: str = Field(min_length=1, max_length=128)
    expression: str = Field(min_length=1, max_length=16_384)
    settings: dict[str, Any] = Field(min_length=1)


def normalize_metric_sets(
    metrics: dict[str, float] | None = None,
    metric_sets: dict[str, dict[str, float]] | None = None,
) -> tuple[dict[str, float], dict[str, dict[str, float]]]:
    """Ensure metric_sets contains canonical 'train'/'is' and 'test'/'os' sets.

    Preserves existing out-of-sample ('test'/'os') metrics when present.
    If out-of-sample metrics are missing, populates 'test' metrics gracefully
    from 'train'/'is' metrics or top-level simulation metrics.
    """
    clean_metrics: dict[str, float] = {}
    if isinstance(metrics, dict):
        for k, v in metrics.items():
            if (
                isinstance(k, str)
                and isinstance(v, (int, float))
                and not isinstance(v, bool)
                and isfinite(v)
            ):
                clean_metrics[k] = float(v)

    raw_sets = metric_sets if isinstance(metric_sets, dict) else {}
    clean_sets: dict[str, dict[str, float]] = {}
    for set_name, raw_set in raw_sets.items():
        if isinstance(set_name, str) and isinstance(raw_set, dict):
            set_vals = {
                k: float(v)
                for k, v in raw_set.items()
                if (
                    isinstance(k, str)
                    and isinstance(v, (int, float))
                    and not isinstance(v, bool)
                    and isfinite(v)
                )
            }
            if set_vals:
                clean_sets[set_name] = set_vals

    # Identify primary available fallback dictionary
    first_set = (
        clean_sets.get("train")
        or clean_sets.get("is")
        or clean_sets.get("test")
        or clean_sets.get("os")
        or (next(iter(clean_sets.values())) if clean_sets else None)
        or clean_metrics
    )

    # Map aliases 'is' -> 'train' and 'os' -> 'test'
    if "train" not in clean_sets and "is" in clean_sets:
        clean_sets["train"] = dict(clean_sets["is"])
    if "test" not in clean_sets and "os" in clean_sets:
        clean_sets["test"] = dict(clean_sets["os"])

    # Populate missing 'train' set gracefully from available sets
    if "train" not in raw_sets and "is" not in raw_sets:
        if "train" not in clean_sets or not clean_sets["train"]:
            if "test" in clean_sets and clean_sets["test"]:
                clean_sets["train"] = dict(clean_sets["test"])
            elif first_set:
                clean_sets["train"] = dict(first_set)
            elif clean_metrics:
                clean_sets["train"] = dict(clean_metrics)

    # Populate missing 'test' set gracefully from available sets
    if "test" not in raw_sets and "os" not in raw_sets:
        if "test" not in clean_sets or not clean_sets["test"]:
            if "train" in clean_sets and clean_sets["train"]:
                clean_sets["test"] = dict(clean_sets["train"])
            elif first_set:
                clean_sets["test"] = dict(first_set)
            elif clean_metrics:
                clean_sets["test"] = dict(clean_metrics)

    # Maintain reciprocal aliases 'is', 'os', and 'train_test'
    if "is" not in clean_sets and "train" in clean_sets:
        clean_sets["is"] = dict(clean_sets["train"])
    if "os" not in clean_sets and "test" in clean_sets:
        clean_sets["os"] = dict(clean_sets["test"])
    if "train_test" not in clean_sets and "test" in clean_sets:
        clean_sets["train_test"] = dict(clean_sets["test"])

    # Ensure clean_metrics is populated if empty but sets exist
    if not clean_metrics and first_set:
        clean_metrics = dict(first_set)

    return clean_metrics, clean_sets


class SimulationResult(StrictModel):
    """Reconciled or explicitly unreconciled simulation outcome."""

    operation_key: str = Field(min_length=1, max_length=256)
    candidate_id: str = Field(min_length=1, max_length=128)
    status: ExternalOperationStatus
    execution_mode: ExecutionMode
    external_id: str | None = None
    alpha_id: str | None = None
    expression: str | None = None
    settings: dict[str, Any] = Field(default_factory=dict)
    metrics: dict[str, float] = Field(default_factory=dict)
    metric_sets: dict[str, dict[str, float]] = Field(default_factory=dict)
    metrics_source: str = "unknown"
    provenance: EvidenceProvenance = EvidenceProvenance.UNKNOWN
    fitness_mode: FitnessMode = FitnessMode.UNKNOWN
    train_dataset_id: str | None = None
    test_dataset_id: str | None = None
    # True when compatibility normalization mirrored a partition; never authoritative.
    holdout_is_derived: bool = False
    # Activity is explicit evidence; zero-valued metrics do not imply activity.
    activity_status: str | None = None
    activity_reason: str | None = None
    long_count: int | None = Field(default=None, ge=0)
    short_count: int | None = Field(default=None, ge=0)
    book_size: float | None = Field(default=None, ge=0)
    concentration: float | None = Field(default=None, ge=0)
    concentration_denominator: int | None = Field(default=None, ge=0)
    quality_grade: str | None = None
    checks: list[dict[str, Any]] = Field(default_factory=list)
    evidence_refs: list[str] = Field(default_factory=list)
    error_code: str | None = None
    observed_at: datetime = Field(default_factory=utc_now)
    failure_context: FailureContext | None = None

    @field_validator("checks", mode="before")
    @classmethod
    def sanitize_checks(cls, value: Any) -> list[dict[str, Any]]:
        """Sanitize checks field so string lists auto-convert to dicts with UNKNOWN result."""
        if not isinstance(value, list):
            return []
        sanitized: list[dict[str, Any]] = []
        for item in value:
            if isinstance(item, str):
                sanitized.append({"name": item, "result": "UNKNOWN"})
            elif isinstance(item, dict):
                sanitized.append(item)
            else:
                sanitized.append({"name": str(item), "result": "UNKNOWN"})
        return sanitized

    @field_validator("metrics")
    @classmethod
    def metrics_are_finite(cls, value: dict[str, float]) -> dict[str, float]:
        """Reject non-numeric metric values at the boundary."""

        for name, metric in value.items():
            if not isinstance(metric, (int, float)) or not isfinite(metric):
                raise ValueError(f"metric {name!r} must be a finite number")
        return value

    @field_validator("metric_sets")
    @classmethod
    def metric_sets_are_finite(
        cls, value: dict[str, dict[str, float]]
    ) -> dict[str, dict[str, float]]:
        for set_name, metrics in value.items():
            for name, metric in metrics.items():
                if not isinstance(metric, (int, float)) or not isfinite(metric):
                    raise ValueError(
                        f"metric set {set_name!r} value {name!r} must be finite"
                    )
        return value

    @model_validator(mode="after")
    def _reject_proxy_simulation_evidence(self) -> Self:
        if self.provenance is EvidenceProvenance.STRUCTURAL_PROXY:
            raise ValueError(
                "STRUCTURAL_PROXY cannot be persisted as simulation evidence"
            )
        return self

    @model_validator(mode="after")
    def _normalize_simulation_metrics(self) -> Self:
        raw_sets = self.metric_sets
        has_explicit_holdout = bool(
            isinstance(raw_sets, dict) and (raw_sets.get("test") or raw_sets.get("os"))
        )
        clean_metrics, clean_sets = normalize_metric_sets(
            self.metrics, self.metric_sets
        )
        object.__setattr__(self, "metrics", clean_metrics)
        if not has_explicit_holdout:
            # Keep the compatibility train/test view for exploration callers,
            # but do not manufacture an OS alias that can look authoritative.
            clean_sets.pop("os", None)
            object.__setattr__(self, "holdout_is_derived", True)
        object.__setattr__(self, "metric_sets", clean_sets)
        return self


class ExternalOperation(StrictModel):
    """Audit identity for an operation that can have an ambiguous outcome."""

    operation_key: str = Field(min_length=1, max_length=256)
    operation_type: str = Field(min_length=1, max_length=64)
    status: ExternalOperationStatus
    request_hash: str = Field(min_length=1, max_length=128)
    external_id: str | None = None
    evidence_refs: list[str] = Field(default_factory=list)
    started_at: datetime = Field(default_factory=utc_now)
    completed_at: datetime | None = None


class SubmissionRequest(StrictModel):
    """Preflight-approved submission intent."""

    operation_key: str = Field(min_length=1, max_length=256)
    candidate_id: str = Field(min_length=1, max_length=128)
    candidate_fingerprint: str = Field(min_length=1, max_length=128)
    policy_version: str = Field(min_length=1, max_length=128)
    evidence_refs: list[str] = Field(min_length=1)
    autonomous_submit_enabled: bool = False
    expression: str | None = Field(default=None, max_length=16_384)
    settings: dict[str, Any] = Field(default_factory=dict)
    alpha_id: str | None = Field(default=None, max_length=256)


class SubmissionRecord(StrictModel):
    """Durable idempotency record for a submission attempt."""

    operation_key: str = Field(min_length=1, max_length=256)
    candidate_id: str | None = Field(default=None, max_length=128)
    candidate_fingerprint: str = Field(min_length=1, max_length=128)
    request_hash: str = Field(min_length=1, max_length=128)
    status: SubmissionStatus
    external_id: str | None = None
    evidence_refs: list[str] = Field(default_factory=list)
    alpha_id: str | None = Field(default=None, max_length=256)
    stage: str | None = Field(default=None, max_length=32)
    date_submitted: datetime | str | None = None
    sharpe: float | None = None
    fitness: float | None = None
    turnover: float | None = None
    returns: float | None = None
    expression: str | None = Field(default=None, max_length=16_384)
    checks: list[dict[str, Any]] = Field(default_factory=list)
    self_correlation: float | None = None
    settings: dict[str, Any] = Field(default_factory=dict)
    raw_payload: dict[str, Any] = Field(default_factory=dict)
    pnl_series: list[float] = Field(default_factory=list)
    failure_context: FailureContext | None = None

    @field_validator("checks", mode="before")
    @classmethod
    def sanitize_checks(cls, value: Any) -> list[dict[str, Any]]:
        """Sanitize checks field so string lists auto-convert to dicts with UNKNOWN result."""
        if not isinstance(value, list):
            return []
        sanitized: list[dict[str, Any]] = []
        for item in value:
            if isinstance(item, str):
                sanitized.append({"name": item, "result": "UNKNOWN"})
            elif isinstance(item, dict):
                sanitized.append(item)
            else:
                sanitized.append({"name": str(item), "result": "UNKNOWN"})
        return sanitized

    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)


class DiagnosticCategory(StrEnum):
    """Categorized root causes of simulation failures on WorldQuant BRAIN."""

    CONCENTRATED_WEIGHT = "CONCENTRATED_WEIGHT"
    LOW_SUB_UNIVERSE_SHARPE = "LOW_SUB_UNIVERSE_SHARPE"
    LOW_SHARPE = "LOW_SHARPE"
    LOW_FITNESS = "LOW_FITNESS"
    NEAR_MISS_FITNESS_TURNOVER_CHURN = "NEAR_MISS_FITNESS_TURNOVER_CHURN"
    LOW_TURNOVER = "LOW_TURNOVER"
    HIGH_TURNOVER = "HIGH_TURNOVER"
    SELF_CORRELATION = "SELF_CORRELATION"
    UNPROTECTED_DIVISION = "UNPROTECTED_DIVISION"
    LOW_COVERAGE = "LOW_COVERAGE"
    GENERAL_SIMULATION_ERROR = "GENERAL_SIMULATION_ERROR"
    OTHER = "OTHER"


class DiagnosticSeverity(StrEnum):
    """Severity level of simulation diagnosis."""

    FATAL = "FATAL"
    CRITICAL = "CRITICAL"
    WARNING = "WARNING"
    INFO = "INFO"


class DiagnosticCue(StrictModel):
    """Specific quantitative failure observation."""

    metric_name: str
    observed_value: float | None = None
    threshold_value: float | None = None
    message: str


class DiagnosticFeedback(StrictModel):
    """Complete diagnostic reflection payload passed to subsequent generation iterations."""

    category: DiagnosticCategory
    severity: DiagnosticSeverity
    title: str
    summary: str
    cues: list[DiagnosticCue] = Field(default_factory=list)
    quantitative_evidence: dict[str, Any] = Field(default_factory=dict)


class SubUniverseRiskSummary(StrictModel):
    """Summary of sub-universe performance degradation and weight concentration risk."""

    has_risk: bool
    low_sub_universe_sharpe: bool = False
    concentrated_weight: bool = False
    sub_universe_sharpe: float | None = None
    weight_concentration: float | None = None
    risk_reasons: list[str] = Field(default_factory=list)


class EvaluationDecision(StrictModel):
    """Versioned decision used by the submit preflight gate."""

    candidate_id: str = Field(min_length=1, max_length=128)
    policy_version: str = Field(min_length=1, max_length=128)
    passed: bool
    status: CandidateStatus = CandidateStatus.EVALUATED
    scorecard: dict[str, float] = Field(default_factory=dict)
    provenance: EvidenceProvenance = EvidenceProvenance.UNKNOWN
    metrics_source: str = "unknown"
    fitness_mode: FitnessMode = FitnessMode.UNKNOWN
    metric_sets: dict[str, dict[str, float]] = Field(default_factory=dict)
    train_dataset_id: str | None = None
    test_dataset_id: str | None = None
    rejection_reasons: list[str] = Field(default_factory=list)
    can_invert: bool = False
    inversion_hint: str | None = None
    inverted_expression: str | None = None
    inverted_scorecard: dict[str, float] = Field(default_factory=dict)
    remediation_variants: list[str] = Field(default_factory=list)
    risk_summary: SubUniverseRiskSummary | None = None
    diagnostic_feedback: list[DiagnosticFeedback] = Field(default_factory=list)
    activity_status: str | None = None
    activity_reason: str | None = None
    concentration: float | None = None
    concentration_denominator: int | None = None
    motif_fingerprint: str | None = None
    motif_attempts: int | None = None
    motif_peak_metric: float | None = None
    failure_context: FailureContext | None = None
