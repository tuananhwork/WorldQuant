"""Typed domain contracts shared by graph nodes and external adapters.

The models deliberately distinguish an operation that failed from one whose
external result is unknown.  A timeout after a browser click must never be
represented as a normal failure that is safe to retry.
"""

from __future__ import annotations

import hashlib
import json
import re
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum, StrEnum
from math import isfinite
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from typing_extensions import Self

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


class FidelityStage(StrEnum):
    SCREENING = "SCREENING"
    STANDARD = "STANDARD"
    ROBUSTNESS = "ROBUSTNESS"


def utc_now() -> datetime:
    """Return a timezone-aware UTC timestamp."""

    return datetime.now(timezone.utc)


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


class EvidenceQuality(StrEnum):
    """Trust level of research evidence; synthetic text is never external evidence."""

    AUTHORITATIVE = "authoritative"
    CITED = "cited"
    PARTIAL_CITED = "partial_cited"
    DEGRADED = "degraded"
    SYNTHETIC_FALLBACK = "synthetic_fallback"
    SYNTHETIC_LLM_DEDUPLICATED = "synthetic_llm_deduplicated"
    UNKNOWN = "unknown"


class ExpectedDirection(StrEnum):
    """Directional prediction made by a hypothesis."""

    POSITIVE = "positive"
    NEGATIVE = "negative"
    NULL = "null"


class HorizonUnit(StrEnum):
    """Units used for an explicitly testable prediction horizon."""

    DAYS = "days"
    WEEKS = "weeks"
    MONTHS = "months"


class Horizon(StrictModel):
    """A bounded forward-looking horizon, never inferred as evidence."""

    value: int = Field(ge=1, le=10_000)
    unit: HorizonUnit


class FalsificationMetricThreshold(StrictModel):
    """Metric threshold for quantitative hypothesis falsification."""

    metric: str
    operator: str  # "<", ">", "<=", ">="
    threshold: float
    rationale: str = ""
    window: str | None = None


class HypothesisFormulation(StrictModel):
    """Bounded structured hypothesis formulation with immutable lineage identity."""

    @model_validator(mode="before")
    @classmethod
    def normalize_provider_shapes(cls, value: Any) -> Any:
        """Accept common JSON-mode provider shapes before strict validation."""

        if not isinstance(value, dict):
            return value
        data = dict(value)
        rationale = data.get("rationale")
        if isinstance(rationale, dict):
            sourced = rationale.get("sourced_evidence", [])
            if isinstance(sourced, list):
                evidence = [str(item).strip() for item in sourced if str(item).strip()]
                data["rationale"] = (
                    "Sourced evidence: " + "; ".join(evidence) if evidence else ""
                )
            else:
                data["rationale"] = str(sourced or "")
            assumptions = rationale.get("assumptions")
            if isinstance(assumptions, list) and not data.get("assumptions"):
                data["assumptions"] = assumptions
        if isinstance(data.get("falsification_thresholds"), dict):
            # Qualitative descriptions cannot become numeric policy thresholds.
            # The graph derives missing thresholds from the active policy.
            data["falsification_thresholds"] = []
        elif isinstance(data.get("falsification_thresholds"), list) and any(
            not isinstance(item, dict) for item in data["falsification_thresholds"]
        ):
            data["falsification_thresholds"] = []
        horizon = data.get("holding_horizon_days")
        if isinstance(horizon, dict):
            for key in ("max", "value", "min"):
                candidate = horizon.get(key)
                if isinstance(candidate, int) and not isinstance(candidate, bool):
                    data["holding_horizon_days"] = candidate
                    break
        elif isinstance(horizon, list):
            numeric_horizons = [
                item
                for item in horizon
                if isinstance(item, int) and not isinstance(item, bool)
            ]
            if numeric_horizons:
                data["holding_horizon_days"] = max(numeric_horizons)
        if data.get("expected_direction") is None:
            data["expected_direction"] = "null"
        elif isinstance(data.get("expected_direction"), str):
            exp_dir = str(data["expected_direction"]).strip()
            if len(exp_dir) > 256:
                data["expected_direction"] = exp_dir[:256]

        for list_field in (
            "falsification_criteria",
            "assumptions",
            "target_proxies",
            "target_categories",
            "target_field_keywords",
            "target_data_descriptions",
            "target_field_descriptions",
            "supporting_claim_ids",
            "target_intents",
        ):
            if list_field in data:
                raw_val = data[list_field]
                if raw_val is None:
                    data[list_field] = []
                elif isinstance(raw_val, str):
                    val_str = raw_val.strip()
                    if not val_str:
                        data[list_field] = []
                    elif any(sep in val_str for sep in (",", ";", "\n")):
                        data[list_field] = [
                            item.strip()
                            for item in re.split(r"[,;\n]+", val_str)
                            if item.strip()
                        ]
                    else:
                        data[list_field] = [val_str]
                elif isinstance(raw_val, list):
                    data[list_field] = [
                        str(item).strip() for item in raw_val if str(item).strip()
                    ]
        descs = data.get("target_field_descriptions")
        if descs and not data.get("target_data_descriptions"):
            data["target_data_descriptions"] = list(descs)
        if "target_intents" in data and isinstance(data["target_intents"], list):
            data["target_intents"] = data["target_intents"][:8]
        return data

    title: str = Field(min_length=1, max_length=256)
    statement: str = Field(min_length=1, max_length=2048)
    rationale: str = Field(default="", max_length=2048)
    # Provider-compatible alias used by evidence-first planners.
    mechanism: str | None = Field(default=None, max_length=2048)
    lineage_id: str | None = Field(default=None, min_length=1, max_length=128)
    context_snapshot_hash: str | None = Field(
        default=None, min_length=64, max_length=64
    )
    target_proxies: list[str] = Field(default_factory=list, max_length=32)
    expected_direction: str = Field(default="positive", max_length=256)
    holding_horizon_days: int = Field(default=20, ge=1, le=10_000)
    falsification_criteria: list[str] = Field(default_factory=list, max_length=32)
    falsification_thresholds: list[FalsificationMetricThreshold] = Field(
        default_factory=list, max_length=32
    )
    target_categories: list[str] = Field(default_factory=list, max_length=16)
    target_field_keywords: list[str] = Field(default_factory=list, max_length=32)
    target_data_descriptions: list[str] = Field(default_factory=list, max_length=16)
    target_field_descriptions: list[str] = Field(default_factory=list, max_length=16)
    supporting_claim_ids: list[str] = Field(default_factory=list, max_length=8)
    target_intents: list[str] = Field(default_factory=list, max_length=8)
    assumptions: list[str] = Field(default_factory=list, max_length=8)


class ResearchHypothesisBatch(StrictModel):
    """Batch of structured hypothesis formulations from LLM or research planning."""

    hypotheses: list[HypothesisFormulation] = Field(min_length=1, max_length=10)


class FalsificationCriterion(StrictModel):
    """Observable rule that can reject a hypothesis."""

    metric: str = Field(min_length=1, max_length=128)
    operator: str = Field(min_length=1, max_length=8)
    threshold: float
    window: str = Field(min_length=1, max_length=128)


class HypothesisContract(StrictModel):
    """Typed, falsifiable hypothesis metadata; fields are not evidence."""

    mechanism: str = Field(min_length=1, max_length=8_192)
    expected_direction: ExpectedDirection
    horizon: Horizon
    conditioning: list[str] = Field(default_factory=list, max_length=64)
    falsification_criteria: list[FalsificationCriterion] = Field(
        min_length=1, max_length=32
    )
    provenance_refs: list[str] = Field(default_factory=list, max_length=128)


class ResearchHypothesisPayload(StrictModel):
    """Structured economic hypothesis payload transferred to Alpha Generation."""

    anomaly_name: str = Field(min_length=1, max_length=256)
    economic_mechanism: str = Field(min_length=1, max_length=4_096)
    expected_direction: ExpectedDirection = Field(default=ExpectedDirection.POSITIVE)
    horizon: Horizon
    target_proxies: list[str] = Field(default_factory=list, max_length=32)
    source_citation: str = Field(default="", max_length=512)


class ResearchClaim(StrictModel):
    """A research claim that is traceable to retrieved source artifacts."""

    claim_id: str = Field(min_length=1, max_length=128)
    text: str = Field(min_length=1, max_length=8_192)
    source_ids: list[str] = Field(min_length=1)
    source_tier: str = Field(default="unknown", min_length=1, max_length=32)
    as_of: datetime
    published_at: datetime | None = None
    leakage_checked: bool = False
    leakage_reasons: list[str] = Field(default_factory=list)
    evidence_quality: EvidenceQuality = EvidenceQuality.UNKNOWN
    locators: list[str] = Field(default_factory=list, max_length=16)
    content_hash: str | None = Field(default=None, min_length=64, max_length=64)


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


class ResearchPacket(StrictModel):
    """Citation-rich research artifact consumed by alpha generation."""

    packet_id: str = Field(min_length=1, max_length=128)
    source_manifest: list[str] = Field(min_length=1)
    artifact_refs: list[str] = Field(default_factory=list)
    claims: list[ResearchClaim] = Field(min_length=1)
    hypothesis: str = Field(min_length=1, max_length=8_192)
    formula_patterns: list[str] = Field(default_factory=list)
    created_at: datetime
    evidence_quality: EvidenceQuality = EvidenceQuality.UNKNOWN
    fallback_reason: str | None = Field(default=None, max_length=512)
    title: str | None = Field(default=None, max_length=512)
    abstract: str | None = Field(default=None, max_length=8_192)
    # Optional for legacy packets: absence means not specified, never inferred evidence.
    mechanism: str | None = Field(default=None, max_length=8_192)
    expected_direction: ExpectedDirection | None = None
    horizon: Horizon | None = None
    conditioning: list[str] = Field(default_factory=list, max_length=64)
    falsification_criteria: list[FalsificationCriterion] = Field(
        default_factory=list, max_length=32
    )
    provenance_refs: list[str] = Field(default_factory=list, max_length=128)
    hypothesis_payload: ResearchHypothesisPayload | None = None
    hypothesis_id: str | None = Field(default=None, max_length=128)
    lineage_id: str | None = Field(default=None, max_length=128)
    context_snapshot_hash: str | None = Field(
        default=None, min_length=64, max_length=64
    )
    target_categories: list[str] = Field(default_factory=list, max_length=16)
    target_field_keywords: list[str] = Field(default_factory=list, max_length=32)
    target_data_descriptions: list[str] = Field(default_factory=list, max_length=16)
    target_field_descriptions: list[str] = Field(default_factory=list, max_length=16)
    supporting_claim_ids: list[str] = Field(default_factory=list, max_length=8)
    target_intents: list[str] = Field(default_factory=list, max_length=8)
    assumptions: list[str] = Field(default_factory=list, max_length=8)
    requested_sources_count: int | None = Field(default=None, ge=0)
    successful_sources_count: int | None = Field(default=None, ge=0)
    theme: str | None = Field(default=None, max_length=128)
    failure_context: FailureContext | None = None
    source_urls: dict[str, str] = Field(default_factory=dict)
    claim_source_map: dict[str, list[str]] = Field(default_factory=dict)
    call_id: str | None = Field(default=None, max_length=128)
    iteration_id: str | None = Field(default=None, max_length=128)
    card_hash: str | None = Field(default=None, max_length=64)

    @model_validator(mode="before")
    @classmethod
    def _sync_descriptions(cls, data: Any) -> Any:
        if isinstance(data, dict):
            descs = data.get("target_field_descriptions")
            if descs and not data.get("target_data_descriptions"):
                data["target_data_descriptions"] = list(descs)
        return data

    @property
    def has_falsifiable_contract(self) -> bool:
        return bool(
            self.mechanism
            and self.expected_direction
            and self.horizon
            and self.falsification_criteria
        )

    @model_validator(mode="after")
    def validate_evidence_provenance(self) -> Self:
        qualities = {claim.evidence_quality for claim in self.claims}
        if self.evidence_quality == EvidenceQuality.SYNTHETIC_FALLBACK:
            if self.fallback_reason is None:
                raise ValueError("synthetic fallback packets require fallback_reason")
            if qualities != {EvidenceQuality.SYNTHETIC_FALLBACK}:
                raise ValueError(
                    "synthetic fallback packet cannot contain cited claims"
                )
        elif EvidenceQuality.SYNTHETIC_FALLBACK in qualities:
            raise ValueError(
                "synthetic fallback evidence cannot be mixed with cited evidence"
            )
        return self

    @property
    def sufficient_for_promotion(self) -> bool:
        # Legacy/unknown packets remain usable for local exploration; only an
        # explicitly synthetic fallback is disqualified from promotion/live submit.
        return self.evidence_quality != EvidenceQuality.SYNTHETIC_FALLBACK

    @field_validator("conditioning", mode="before")
    @classmethod
    def sanitize_conditioning(cls, value: list[str] | None) -> list[str]:
        if not value:
            return []
        from brain_research.application.hypothesis_planning import (
            _UNSUPPORTED_INTENT_MARKERS,
        )

        return [
            str(item)
            for item in value
            if not any(
                marker in str(item).lower() for marker in _UNSUPPORTED_INTENT_MARKERS
            )
        ]

    @field_validator("claims")
    @classmethod
    def all_claims_checked(cls, value: list[ResearchClaim]) -> list[ResearchClaim]:
        if not all(claim.leakage_checked for claim in value):
            raise ValueError("all research claims must pass leakage checking")
        return value


class TransferabilityStatus(StrEnum):
    """Whether research evidence can support the active equity hypothesis."""

    DIRECT = "DIRECT"
    TRANSFERABLE_WITH_JUSTIFICATION = "TRANSFERABLE_WITH_JUSTIFICATION"
    NOT_TRANSFERABLE = "NOT_TRANSFERABLE"
    UNVERIFIED = "UNVERIFIED"
    BLOCKED = "BLOCKED"


class MappingKind(StrEnum):
    """How an economic intent is represented by a catalog field."""

    DIRECT = "DIRECT"
    APPROVED_PROXY = "APPROVED_PROXY"
    UNSUPPORTED = "UNSUPPORTED"


class IntentMapStatus(StrEnum):
    SUPPORTED = "SUPPORTED"
    PARTIAL = "PARTIAL"
    UNSUPPORTED = "UNSUPPORTED"
    UNSUPPORTED_METADATA = "UNSUPPORTED_METADATA"


class ExpressionCoverageStatus(StrEnum):
    SUPPORTED = "SUPPORTED"
    PARTIAL = "PARTIAL"
    UNSUPPORTED = "UNSUPPORTED"
    UNSUPPORTED_METADATA = "UNSUPPORTED_METADATA"
    INVALID = "INVALID"
    DUPLICATE = "DUPLICATE"


class PipelineV2Mode(StrEnum):
    """Rollout phase for the additive contract-first pipeline."""

    SHADOW = "shadow"
    CANARY = "canary"
    ENFORCED = "enforced"


class CanonicalHypothesisCard(StrictModel):
    """Immutable source of truth shared by research, planning, and generation.

    ``ResearchPacket`` and ``ResearchHypothesis`` remain in the model for
    checkpoint compatibility, but a new run should carry this card whenever it
    crosses a graph-node boundary.  The hash is derived from every field other
    than ``card_hash`` and therefore detects accidental re-formulation between
    nodes.
    """

    model_config = ConfigDict(extra="forbid", frozen=True, validate_assignment=False)

    hypothesis_id: str = Field(min_length=1, max_length=128)
    card_version: str = Field(default="1", min_length=1, max_length=32)
    card_hash: str = Field(default="", min_length=0, max_length=64)
    goal_id: str = Field(default="goal-legacy", min_length=1, max_length=128)
    lineage_id: str = Field(min_length=1, max_length=128)
    statement: str = Field(min_length=1, max_length=8_192)
    economic_mechanism: str = Field(default="", max_length=8_192)
    expected_direction: ExpectedDirection | str = ExpectedDirection.NULL
    holding_horizon_days: int = Field(default=20, ge=1, le=10_000)
    target_region: str = Field(default="USA", min_length=1, max_length=64)
    target_universe: str = Field(default="TOP3000", min_length=1, max_length=128)
    target_delay: str = Field(default="1", min_length=1, max_length=16)
    required_intents: list[str] = Field(default_factory=list, max_length=4)
    allowed_proxy_intents: list[str] = Field(default_factory=list, max_length=32)
    target_categories: list[str] = Field(default_factory=list, max_length=32)
    supporting_claim_ids: list[str] = Field(default_factory=list, max_length=32)
    provenance_refs: list[str] = Field(default_factory=list, max_length=128)
    source_universe: str = Field(default="", max_length=256)
    transferability_status: TransferabilityStatus = TransferabilityStatus.UNVERIFIED
    transferability_reason: str = Field(default="", max_length=2_048)
    falsification_criteria: list[str] = Field(default_factory=list, max_length=32)
    falsification_thresholds: list[FalsificationMetricThreshold] = Field(
        default_factory=list, max_length=32
    )
    assumptions: list[str] = Field(default_factory=list, max_length=32)

    @model_validator(mode="before")
    @classmethod
    def _normalize_compat_fields(cls, data: Any) -> Any:
        if isinstance(data, dict):
            d = dict(data)
            thesis_val = d.pop("economic_thesis", None)
            title_val = d.pop("title", None)
            if "statement" not in d:
                d["statement"] = str(thesis_val or title_val or "hypothesis statement")
            if "economic_mechanism" not in d and "causal_mechanism" in d:
                d["economic_mechanism"] = str(d.pop("causal_mechanism"))
            else:
                d.pop("causal_mechanism", None)
            if "lineage_id" not in d:
                d["lineage_id"] = str(d.get("hypothesis_id") or "lineage-default")
            if "holding_horizon_days" not in d and "horizon" in d:
                val = getattr(d.pop("horizon"), "value", None)
                d["holding_horizon_days"] = int(val if val is not None else 20)
            else:
                d.pop("horizon", None)
            if "falsification_criteria" not in d and "falsifiers" in d:
                d["falsification_criteria"] = list(d.pop("falsifiers"))
            else:
                d.pop("falsifiers", None)
            return d
        return data

    @field_validator("required_intents", mode="before")
    @classmethod
    def _validate_required_intents(cls, value: Any) -> list[str]:
        if isinstance(value, (list, set, tuple)):
            return [str(item) for item in value if str(item).strip()][:4]
        return []

    @field_validator("target_delay", mode="before")
    @classmethod
    def _normalize_delay(cls, value: object) -> str:
        return str(value if value is not None else "1")

    @field_validator("expected_direction", mode="before")
    @classmethod
    def _normalize_direction(cls, value: object) -> str:
        return str(value or ExpectedDirection.NULL.value).strip().lower()

    @model_validator(mode="after")
    def _derive_hash(self) -> Self:
        payload = self.model_dump(mode="json", exclude={"card_hash"})
        encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
        digest = hashlib.sha256(encoded).hexdigest()
        if self.card_hash and self.card_hash != digest:
            raise ValueError("card_hash does not match canonical hypothesis card")
        object.__setattr__(self, "card_hash", digest)
        return self

    @classmethod
    def from_hypothesis(
        cls,
        hypothesis: "ResearchHypothesis | HypothesisFormulation | dict[str, Any]",
        *,
        packet: ResearchPacket | None = None,
        goal: ResearchGoal | None = None,
        target_region: str | None = None,
        target_universe: str | None = None,
        target_delay: str | int | None = None,
        transferability_status: TransferabilityStatus | str | None = None,
        transferability_reason: str = "",
    ) -> "CanonicalHypothesisCard":
        """Project legacy structured inputs into one immutable card."""

        raw = (
            hypothesis.model_dump(mode="json")
            if isinstance(hypothesis, BaseModel)
            else dict(hypothesis)
        )
        packet_data = packet.model_dump(mode="json") if packet is not None else {}
        goal_data = goal.model_dump(mode="json") if goal is not None else {}
        criteria = list(
            raw.get("falsification_criteria")
            or packet_data.get("falsification_criteria")
            or []
        )
        criteria_text: list[str] = []
        thresholds: list[FalsificationMetricThreshold] = []
        for item in criteria:
            if isinstance(item, dict):
                thresholds.append(
                    FalsificationMetricThreshold(
                        metric=str(item.get("metric", "unknown")),
                        operator=str(item.get("operator", "")),
                        threshold=float(item.get("threshold", 0.0)),
                        rationale=str(item.get("rationale", "")),
                    )
                )
                criteria_text.append(
                    f"{item.get('metric', '')}{item.get('operator', '')}{item.get('threshold', '')}"
                )
            else:
                criteria_text.append(str(item))
        for item in raw.get("falsification_thresholds") or []:
            thresholds.append(FalsificationMetricThreshold.model_validate(item))
        direction = (
            raw.get("expected_direction")
            or packet_data.get("expected_direction")
            or ExpectedDirection.NULL
        )
        if isinstance(direction, dict):
            direction = direction.get("value", ExpectedDirection.NULL.value)
        raw_required = list(
            raw.get("required_intents")
            or raw.get("target_intents")
            or packet_data.get("target_intents")
            or raw.get("conditioning")
            or packet_data.get("conditioning")
            or []
        )
        required = raw_required[:4]
        proxies = list(
            dict.fromkeys(
                list(
                    raw.get("allowed_proxy_intents") or raw.get("target_proxies") or []
                )
                + raw_required[4:]
            )
        )
        hypothesis_id = str(
            raw.get("hypothesis_id")
            or packet_data.get("hypothesis_id")
            or "hypothesis-legacy"
        )
        lineage_id = str(
            raw.get("lineage_id") or packet_data.get("lineage_id") or hypothesis_id
        )
        status = (
            transferability_status
            or packet_data.get("transferability_status")
            or TransferabilityStatus.UNVERIFIED
        )
        if not isinstance(status, TransferabilityStatus):
            status = TransferabilityStatus(str(status))
        return cls(
            hypothesis_id=hypothesis_id,
            card_version="1",
            goal_id=str(
                raw.get("goal_id")
                or packet_data.get("goal_id")
                or goal_data.get("goal_id")
                or "goal-legacy"
            ),
            lineage_id=lineage_id,
            statement=str(
                raw.get("statement") or packet_data.get("hypothesis") or ""
            ).strip(),
            economic_mechanism=str(
                raw.get("mechanism")
                or raw.get("rationale")
                or packet_data.get("mechanism")
                or ""
            ).strip(),
            expected_direction=direction,
            holding_horizon_days=int(
                raw.get("holding_horizon_days")
                or (raw.get("horizon") or {}).get("value", 20)
                if isinstance(raw.get("horizon"), dict)
                else raw.get("holding_horizon_days") or 20
            ),
            target_region=str(target_region or goal_data.get("target_region") or "USA"),
            target_universe=str(
                target_universe or goal_data.get("target_universe") or "TOP3000"
            ),
            target_delay=str(
                target_delay
                if target_delay is not None
                else goal_data.get("target_delay") or "1"
            ),
            required_intents=[str(item) for item in required if str(item).strip()][:4],
            allowed_proxy_intents=[str(item) for item in proxies if str(item).strip()],
            target_categories=list(
                raw.get("target_categories")
                or packet_data.get("target_categories")
                or []
            ),
            supporting_claim_ids=list(
                raw.get("supporting_claim_ids")
                or packet_data.get("supporting_claim_ids")
                or []
            ),
            provenance_refs=list(
                raw.get("provenance_refs")
                or packet_data.get("provenance_refs")
                or packet_data.get("source_manifest")
                or []
            ),
            source_universe=str(packet_data.get("source_universe") or ""),
            transferability_status=status,
            transferability_reason=transferability_reason
            or str(packet_data.get("transferability_reason") or ""),
            falsification_criteria=criteria_text,
            falsification_thresholds=thresholds,
            assumptions=list(
                raw.get("assumptions") or packet_data.get("assumptions") or []
            ),
        )


class FieldIntentBinding(StrictModel):
    """Authoritative mapping between one economic intent and catalog fields."""

    intent: str = Field(min_length=1, max_length=256)
    selected_fields: list[str] = Field(default_factory=list, max_length=32)
    mapping_kind: MappingKind
    economic_equivalence_score: float = Field(default=0.0, ge=0.0, le=1.0)
    category: str = "unknown"
    data_type: str = "unknown"
    unit: str | None = None
    is_event: bool | None = None
    supported_horizons: list[int] = Field(default_factory=list, max_length=64)
    delay: int | None = Field(default=None, ge=0)
    coverage: float | None = Field(default=None, ge=0.0, le=1.0)
    approved_operators: list[str] = Field(default_factory=list, max_length=64)
    rationale: str = Field(default="", max_length=2_048)
    metadata_authoritative: bool = False


class FieldIntentMap(StrictModel):
    """Complete mapping result for all required intents of a card."""

    hypothesis_id: str
    card_hash: str
    bindings: list[FieldIntentBinding] = Field(default_factory=list, max_length=128)
    required_intents: list[str] = Field(default_factory=list, max_length=64)
    covered_intents: list[str] = Field(default_factory=list, max_length=64)
    missing_intents: list[str] = Field(default_factory=list, max_length=64)
    status: IntentMapStatus
    reasons: list[str] = Field(default_factory=list, max_length=64)

    @property
    def mapped_fields(self) -> list[str]:
        fields: list[str] = []
        for binding in self.bindings:
            if binding.selected_fields:
                fields.extend(binding.selected_fields)
        return list(dict.fromkeys(fields))


class ExpressionCoverage(StrictModel):
    """Intent and catalog coverage computed from a parsed candidate expression."""

    expression: str
    used_fields: list[str] = Field(default_factory=list, max_length=128)
    covered_intents: list[str] = Field(default_factory=list, max_length=64)
    missing_intents: list[str] = Field(default_factory=list, max_length=64)
    unsupported_fields: list[str] = Field(default_factory=list, max_length=128)
    status: ExpressionCoverageStatus
    reasons: list[str] = Field(default_factory=list, max_length=64)
    semantic_signature: str = ""


class ExperimentBranch(StrictModel):
    """One independent remediation branch emitted by the controller."""

    branch_id: str
    strategy: str
    rationale: str = ""
    proposed_expression: str | None = None
    parameters: dict[str, Any] = Field(default_factory=dict)


class ExperimentDirective(StrictModel):
    """Closed-loop controller decision, including simulation disposition."""

    decision: str
    root_cause_code: str = ""
    reason: str = ""
    branches: list[ExperimentBranch] = Field(default_factory=list, max_length=8)
    simulate: bool = False
    stop: bool = False
    pivot: bool = False
    retry_count: int = Field(default=0, ge=0)
    history_count: int = Field(default=0, ge=0)
    saturation_count: int = Field(default=0, ge=0)
    recommended_next_actions: list[str] = Field(default_factory=list, max_length=16)


class TerminalSummary(StrictModel):
    """Explicit terminal/iteration outcome for tracing and checkpoint replay."""

    terminal_gate: str
    terminal_reason: str
    hypothesis_id: str | None = None
    card_hash: str | None = None
    field_gate_status: str | None = None
    candidate_disposition: str | None = None
    history_count: int = 0
    decision: str | None = None
    simulation_attempted: bool = False
    simulation_status: str | None = None
    evaluation_status: str | None = None
    metrics_completeness: str = "unknown"
    submission_attempted: bool = False
    submission_status: str | None = None


class AlphaCandidate(StrictModel):
    """Candidate expression and its lineage/fingerprint."""

    candidate_id: str = Field(min_length=1, max_length=128)
    expression: str = Field(min_length=1, max_length=16_384)
    fingerprint: str = Field(min_length=1, max_length=128)
    status: CandidateStatus = CandidateStatus.GENERATED
    lineage: list[str] = Field(default_factory=list)
    alpha_id: str | None = Field(default=None, max_length=128)
    version: int = Field(default=1, ge=1)
    hypothesis_id: str | None = Field(default=None, max_length=128)
    plan_id: str | None = Field(default=None, max_length=128)
    failure_context: FailureContext | None = None
    is_orphaned: bool = False
    card_hash: str | None = Field(default=None, max_length=64)
    semantic_signature: str | None = Field(default=None, max_length=128)
    field_intents: list[str] = Field(default_factory=list, max_length=64)


class RefinedAlphaCandidate(StrictModel):
    """Single candidate expression produced by the LLM Alpha Refiner."""

    expression: str = Field(min_length=1, max_length=16_384)
    rationale: str = Field(default="", max_length=4096)
    intended_improvements: list[str] = Field(default_factory=list)


class AlphaRefinementResponse(StrictModel):
    """Structured response contract for pure-LLM alpha formula refinement."""

    refined_candidates: list[RefinedAlphaCandidate] = Field(
        default_factory=list, max_length=12
    )


class SyntaxRepairResponse(StrictModel):
    """Minimal schema for deterministic AST syntax repair."""

    expression: str = Field(min_length=1, max_length=2048)


class StrategicDecisionType(str, Enum):
    """High-level strategic path selected by the LLM Strategist."""

    DEEP_REFINE = "DEEP_REFINE"
    ORTHOGONAL_PIVOT = "ORTHOGONAL_PIVOT"
    EXPLORATION_JUMP = "EXPLORATION_JUMP"
    CONTINUE_HYPOTHESIS = "CONTINUE_HYPOTHESIS"
    NEW_HYPOTHESIS = "NEW_HYPOTHESIS"
    PROMOTE = "PROMOTE"
    ABANDON = "ABANDON"


class StrategicDirective(StrictModel):
    """Actionable guidance for mathematical alpha formula engineering."""

    action: str = Field(description="Actionable guidance for formula engineering")
    intended_improvement: str = Field(
        description="Target metric to improve, e.g. Sharpe, Turnover, Margin"
    )


class CandidateDispositionType(str, Enum):
    """Actionable disposition assigned to each candidate in a batch by the LLM Strategist."""

    PROMOTE = "PROMOTE"
    REFINE = "REFINE"
    DISCARD = "DISCARD"


class CandidateBatchDisposition(StrictModel):
    """Specific disposition decision for a candidate within the evaluated batch."""

    candidate_id: str = Field(description="ID of the evaluated candidate")
    disposition: CandidateDispositionType = Field(
        default=CandidateDispositionType.DISCARD,
        description="Strategic disposition (PROMOTE, REFINE, or DISCARD)",
    )


class SynthesisReflectionDecision(StrictModel):
    """Structured response contract for pure-LLM Strategist reflection and decision."""

    economic_diagnosis: str = Field(
        description="Deep qualitative and quantitative analysis of the observed market anomaly and failure bottlenecks"
    )
    chosen_decision: StrategicDecisionType = Field(
        description="High-level strategic path selected by the LLM Strategist"
    )
    target_candidate_id: str | None = Field(
        default=None,
        description="Specific candidate ID in lineage to evolve from, enabling natural peak rollback",
    )
    confidence_score: float = Field(
        default=0.85,
        ge=0.0,
        le=1.0,
        description="Confidence in the proposed direction",
    )
    strategic_directives: list[StrategicDirective] = Field(
        default_factory=list,
        description="Specific, non-prescriptive mathematical instructions for the Modeler",
    )
    forbidden_motifs: list[str] = Field(
        default_factory=list,
        description="Mathematical patterns or operators to avoid",
    )
    suggested_operator_pool: list[str] = Field(
        default_factory=list,
        description="Allowed catalog operators relevant to this strategy",
    )
    batch_dispositions: list[CandidateBatchDisposition] = Field(
        default_factory=list,
        description="Autonomous disposition for each individual candidate in the evaluated batch (PROMOTE, REFINE, or DISCARD)",
    )


class DataCartographyConceptMapping(StrictModel):
    """Mapping of a single economic concept from the hypothesis to specific catalog datafields (ADR-181)."""

    concept_name: str = Field(description="Name or description of the economic/accounting concept")
    selected_fields: list[str] = Field(
        default_factory=list,
        description="Catalog datafields selected to represent this economic concept",
    )
    rationale: str = Field(
        default="",
        description="Economic and quantitative justification for selecting these specific datafields",
    )


class DataCartographyContract(StrictModel):
    """Authoritative contract output produced by the DataCartographerAgent via tool exploration (ADR-181)."""

    cartography_status: str = Field(
        default="COMPLETED",
        description="Status of the data cartography exploration (COMPLETED, PARTIAL, FAILED)",
    )
    reasoning_summary: str = Field(
        default="",
        description="Synthesis explaining how the selected fields fulfill all hypothesis pillars without redundancy",
    )
    mapped_concepts: list[DataCartographyConceptMapping] = Field(
        default_factory=list,
        description="Detailed concept-by-concept datafield mapping",
    )
    final_selected_fields: list[str] = Field(
        default_factory=list,
        description="Authoritative, deduplicated list of catalog datafields for expression generation",
    )
    suggested_grouping_field: str = Field(
        default="subindustry",
        description="Canonical classification field to anchor cross-sectional grouping and neutralization",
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


class OperatorFamilyRecommendation(StrictModel):
    """Recommended mathematical operator families with theoretical rationale and trade-offs."""

    family_name: str
    suggested_operators: list[str]
    rationale: str
    trade_offs: str = ""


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
    recommended_operator_families: list[OperatorFamilyRecommendation] = Field(
        default_factory=list
    )
    quantitative_evidence: dict[str, Any] = Field(default_factory=dict)


class CoverageGateAction(StrEnum):
    """Action determined by pre-simulation coverage validation."""

    ALLOW = "ALLOW"
    WARN = "WARN"
    BLOCK = "BLOCK"


class CoverageGateResult(StrictModel):
    """Validation result of field coverage across candidate AST."""

    passed: bool
    action: CoverageGateAction
    min_coverage: float
    violating_fields: list[dict[str, Any]] = Field(default_factory=list)
    message: str = ""


class SafeDivisionLintResult(StrictModel):
    """Static linter result for unprotected division detection."""

    is_safe: bool
    unprotected_div_count: int = 0
    warnings: list[str] = Field(default_factory=list)
    shielded_expression: str | None = None


class InvestmentThemeEnum(StrEnum):
    """Orthogonal investment research themes spanning 84 Datasets."""

    ANALYST_CONSENSUS = "analyst_consensus"
    SHORT_INTEREST = "short_interest"
    INSTITUTIONAL_FLOW = "institutional_flow"
    FOOTNOTES_CONSERVATISM = "footnotes_conservatism"
    MARKET_MICROSTRUCTURE = "market_microstructure"
    ESG_ALTERNATIVE = "esg_alternative"
    FUNDAMENTAL_QUALITY = "fundamental_quality"
    PRICE_VOLUME_REVERSION = "price_volume_reversion"


class DecorrelationPreCheckResult(StrictModel):
    """In-memory decorrelation pre-check result against known submitted alphas."""

    passed: bool
    max_jaccard_similarity: float
    correlated_alpha_id: str | None = None
    conflicting_fields: list[str] = Field(default_factory=list)
    message: str = ""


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


class ResearchGoal(StrictModel):
    """Long-term research objective guiding hypothesis formation and experiments."""

    goal_id: str = Field(min_length=1, max_length=128)
    description: str = Field(min_length=1, max_length=8_192)
    target_universe: str = "TOP3000"
    target_region: str = "USA"
    target_delay: str = "1"
    max_hypotheses: int = Field(default=20, ge=1, le=100)
    max_experiments_per_hypothesis: int = Field(default=25, ge=1, le=100)
    created_at: datetime = Field(default_factory=utc_now)


class HypothesisStatus(StrEnum):
    PROPOSED = "PROPOSED"
    ACTIVE = "ACTIVE"
    VALIDATED = "VALIDATED"
    REJECTED = "REJECTED"
    ABANDONED = "ABANDONED"
    EXHAUSTED = "EXHAUSTED"
    EXPLORATION_ONLY = "EXPLORATION_ONLY"
    UNSUPPORTED_CATALOG_GATE = "UNSUPPORTED_CATALOG_GATE"
    UNSUPPORTED_DATA = "UNSUPPORTED_DATA"
    CONTRACT_GATE_BLOCKED = "CONTRACT_GATE_BLOCKED"


class ResearchHypothesis(StrictModel):
    """An economic or market hypothesis to be tested by experiments."""

    hypothesis_id: str = Field(min_length=1, max_length=128)
    packet_id: str | None = Field(default=None, max_length=128)
    goal_id: str | None = None
    title: str = ""
    statement: str = Field(min_length=1, max_length=8_192)
    status: HypothesisStatus = HypothesisStatus.PROPOSED
    rationale: str = ""
    tags: list[str] = Field(default_factory=list)
    parent_hypothesis_id: str | None = None
    lineage_id: str | None = Field(default=None, max_length=128)
    context_snapshot_hash: str | None = Field(
        default=None, min_length=64, max_length=64
    )
    # Optional fields preserve legacy persistence while making new hypotheses testable.
    mechanism: str | None = Field(default=None, max_length=8_192)
    expected_direction: ExpectedDirection | None = None
    horizon: Horizon | None = None
    conditioning: list[str] = Field(default_factory=list, max_length=64)
    falsification_criteria: list[FalsificationCriterion] = Field(
        default_factory=list, max_length=32
    )
    provenance_refs: list[str] = Field(default_factory=list, max_length=128)
    target_categories: list[str] = Field(default_factory=list)
    target_field_keywords: list[str] = Field(default_factory=list)
    target_data_descriptions: list[str] = Field(default_factory=list)
    target_field_descriptions: list[str] = Field(default_factory=list)
    supporting_claim_ids: list[str] = Field(default_factory=list, max_length=8)
    target_intents: list[str] = Field(default_factory=list, max_length=8)
    assumptions: list[str] = Field(default_factory=list, max_length=8)
    card_hash: str | None = Field(default=None, max_length=64)
    anomaly_name: str | None = Field(default=None, max_length=512)
    source_citation: str | None = Field(default=None, max_length=512)
    theme: str | None = None
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)

    @model_validator(mode="before")
    @classmethod
    def _sync_descriptions(cls, data: Any) -> Any:
        if isinstance(data, dict):
            descs = data.get("target_field_descriptions")
            if descs and not data.get("target_data_descriptions"):
                data["target_data_descriptions"] = list(descs)
        return data

    @property
    def has_falsifiable_contract(self) -> bool:
        """Whether explicit contract fields are complete; never evidence."""
        return bool(
            self.mechanism
            and self.expected_direction
            and self.horizon
            and self.falsification_criteria
        )

    @property
    def semantic_fingerprint(self) -> str:
        norm = " ".join(re.findall(r"\w+", self.statement.lower()))
        return hashlib.sha256(norm.encode("utf-8")).hexdigest()


Hypothesis = ResearchHypothesis


class ExperimentType(StrEnum):
    INITIAL_ALPHA = "INITIAL_ALPHA"
    MUTATION = "MUTATION"
    MUTATION_SEARCH = "MUTATION_SEARCH"
    SMOOTHING = "SMOOTHING"
    PARAMETER_TUNING = "PARAMETER_TUNING"
    PARAMETER_OPTIMIZATION = "PARAMETER_OPTIMIZATION"
    NEUTRALIZATION = "NEUTRALIZATION"
    DECAY_TEST = "DECAY_TEST"
    SUBUNIVERSE_TEST = "SUBUNIVERSE_TEST"
    ROBUSTNESS_TEST = "ROBUSTNESS_TEST"
    PORTFOLIO_TEST = "PORTFOLIO_TEST"
    CROSSOVER = "CROSSOVER"
    EXPLORATION_JUMP = "EXPLORATION_JUMP"
    ORTHOGONAL_JUMP = "ORTHOGONAL_JUMP"
    CROSS_CATEGORY_PAIRING = "CROSS_CATEGORY_PAIRING"


class ResearchDecision(StrEnum):
    PIVOT = "PIVOT"


class ExperimentDecision(StrEnum):
    CONTINUE_HYPOTHESIS = "CONTINUE_HYPOTHESIS"
    MODIFY_HYPOTHESIS = "MODIFY_HYPOTHESIS"
    MUTATE_CANDIDATE = "MUTATE_CANDIDATE"
    NEW_HYPOTHESIS = "NEW_HYPOTHESIS"
    ROBUSTNESS_TEST = "ROBUSTNESS_TEST"
    PORTFOLIO_TEST = "PORTFOLIO_TEST"
    ABANDON = "ABANDON"
    PROMOTE = "PROMOTE"
    CROSSOVER = "CROSSOVER"
    EXPLORATION_JUMP = "EXPLORATION_JUMP"
    PIVOT = "PIVOT"


class ExperimentPlan(StrictModel):
    """Structured plan for the next experiment selected by the planner."""

    plan_id: str = Field(min_length=1, max_length=128)
    hypothesis_id: str = Field(min_length=1, max_length=128)
    objective: str = Field(min_length=1, max_length=8_192)
    experiment_type: ExperimentType = ExperimentType.INITIAL_ALPHA
    proposed_expression: str | None = None
    parameters: dict[str, Any] = Field(default_factory=dict)
    rationale: str = ""
    expected_information_gain: float = Field(default=0.5, ge=0.0, le=1.0)
    expected_cost: float = Field(default=0.0, ge=0.0)
    priority: int = Field(default=1, ge=1, le=10)
    parent_experiment_id: str | None = None
    target_region: str = "USA"
    target_universe: str = "TOP3000"
    settings: dict[str, str] = Field(default_factory=dict)
    card_hash: str | None = Field(default=None, max_length=64)
    required_intents: list[str] = Field(default_factory=list, max_length=64)
    created_at: datetime = Field(default_factory=utc_now)


ResearchPlan = ExperimentPlan


class CandidateGenerationRequest(StrictModel):
    """Request for generating candidate alphas for a specified region/universe."""

    request_id: str = Field(min_length=1, max_length=128)
    hypothesis_id: str = Field(min_length=1, max_length=128)
    plan_id: str | None = None
    target_region: str = "USA"
    target_universe: str = "TOP3000"
    settings: dict[str, str] = Field(default_factory=dict)
    base_expression: str | None = None
    experiment_type: str = "INITIAL_ALPHA"
    created_at: datetime = Field(default_factory=utc_now)


class ResearchFinding(StrictModel):
    """Structured knowledge synthesized from completed experiments."""

    finding_id: str = Field(min_length=1, max_length=128)
    hypothesis_id: str = Field(min_length=1, max_length=128)
    hypothesis_statement: str = Field(default="", max_length=8_192)
    conclusion: str = Field(min_length=1, max_length=8_192)
    confidence: float = Field(default=0.5, ge=0.0, le=1.0)
    evidence_summary: str = Field(default="", max_length=16_384)
    supporting_experiments: list[str] = Field(default_factory=list)
    contradicting_experiments: list[str] = Field(default_factory=list)
    failure_patterns: list[str] = Field(default_factory=list)
    recommended_next_actions: list[str] = Field(default_factory=list)
    tags: list[str] = Field(default_factory=list)
    theme: str | None = None
    failure_mode: str | None = None
    target_fields: list[str] = Field(default_factory=list)
    # Additive closed-loop fields.  Defaults keep legacy finding fixtures and
    # checkpoints readable while making every new finding actionable.
    parent_experiment_id: str | None = None
    root_cause_code: str | None = None
    evidence_experiment_ids: list[str] = Field(default_factory=list)
    branch_directives: list[Any] = Field(default_factory=list, max_length=8)
    stop_rule: str | dict[str, Any] | None = None
    history_count: int = Field(default=0, ge=0)
    created_at: datetime = Field(default_factory=utc_now)


Finding = ResearchFinding


class ResearchMemoryItem(StrictModel):
    """A prioritized knowledge item retrieved across research runs."""

    item_id: str = Field(min_length=1, max_length=128)
    item_type: str = Field(min_length=1, max_length=64)
    key: str = Field(min_length=1, max_length=256)
    summary: str = Field(min_length=1, max_length=8_192)
    content: dict[str, Any] = Field(default_factory=dict)
    tags: list[str] = Field(default_factory=list)
    relevance_score: float = Field(default=1.0, ge=0.0, le=1.0)
    created_at: datetime = Field(default_factory=utc_now)


def _default_experiment_id() -> str:
    return f"exp-{uuid.uuid4().hex[:12]}"


class CandidateExperiment(StrictModel):
    """Tracked experiment recording candidate, simulation, evaluation, and decision."""

    candidate: AlphaCandidate
    simulation: SimulationResult | None = None
    evaluation: EvaluationDecision | None = None
    experiment_id: str = Field(default_factory=_default_experiment_id)
    run_id: str | None = None
    parent_experiment_id: str | None = None
    hypothesis_id: str = "default-hypothesis"
    experiment_type: ExperimentType = ExperimentType.INITIAL_ALPHA
    experiment_config: dict[str, Any] = Field(default_factory=dict)
    metrics: dict[str, float] = Field(default_factory=dict)
    rejection_reasons: list[str] = Field(default_factory=list)
    analysis: str = ""
    theme: str | None = None
    decision: Any | None = None
    passed: bool | None = Field(default=None)
    lineage: list[str] = Field(default_factory=list)
    semantic_signature: str | None = Field(default=None, max_length=128)
    root_cause_code: str | None = None
    candidate_disposition: str | None = None
    created_at: datetime = Field(default_factory=utc_now)

    def model_post_init(self, __context: Any) -> None:
        if not self.metrics and self.simulation is not None:
            object.__setattr__(self, "metrics", dict(self.simulation.metrics))
        if not self.rejection_reasons and self.evaluation is not None:
            object.__setattr__(
                self, "rejection_reasons", list(self.evaluation.rejection_reasons)
            )
        if self.passed is None and self.evaluation is not None:
            object.__setattr__(self, "passed", self.evaluation.passed)

    @property
    def simulation_result(self) -> SimulationResult | None:
        return self.simulation

    @property
    def alpha(self) -> AlphaCandidate:
        return self.candidate

    @property
    def expression(self) -> str:
        return self.candidate.expression


Experiment = CandidateExperiment
CandidateSimulation = SimulationResult
CandidateEvaluation = EvaluationDecision


class AuditEvent(StrictModel):
    """Append-only event emitted for every graph node/external operation."""

    event_id: str = Field(min_length=1, max_length=128)
    run_id: str = Field(min_length=1, max_length=128)
    node: str = Field(min_length=1, max_length=128)
    event_type: str = Field(min_length=1, max_length=128)
    payload: dict[str, Any] = Field(default_factory=dict)
    occurred_at: datetime = Field(default_factory=utc_now)


@dataclass(frozen=True)
class CorrelationRecord:
    target_alpha_id: str
    correlation: float
    sharpe: float | None = None
    fitness: float | None = None
    candidate_id: str | None = None


@dataclass(frozen=True)
class CorrelationFeedback:
    alpha_id: str
    failed_check: str = "SELF_CORRELATION"
    max_correlation: float = 0.0
    correlated_records: list[CorrelationRecord] = field(default_factory=list)
    detected_toxic_denominators: list[str] = field(default_factory=list)
    detected_toxic_operators: list[str] = field(default_factory=list)
    correlated_alpha_ids: list[str] = field(default_factory=list)
    raw_json: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.correlated_alpha_ids and self.correlated_records:
            object.__setattr__(
                self,
                "correlated_alpha_ids",
                [
                    r.target_alpha_id
                    for r in self.correlated_records
                    if r.target_alpha_id
                ],
            )
        elif self.correlated_alpha_ids and not self.correlated_records:
            object.__setattr__(
                self,
                "correlated_records",
                [
                    CorrelationRecord(
                        target_alpha_id=tid, correlation=self.max_correlation
                    )
                    for tid in self.correlated_alpha_ids
                ],
            )


@dataclass(frozen=True)
class ASTPrefilterResult:
    candidate_id: str
    passed_fast_pass: bool
    max_ast_similarity: float
    matched_alpha_id: str | None = None
    reason: str = ""


@dataclass(frozen=True)
class DecorrelationCheckResult:
    candidate_id: str
    is_decorrelated: bool
    fast_pass_rejected: bool
    max_ast_similarity: float
    max_correlation: float | None = None
    correlated_alpha_id: str | None = None
    reason: str = ""


class SignalReturnVector(StrictModel):
    """PnL / return vector representation of an alpha candidate for offline correlation memory."""

    alpha_id: str = Field(min_length=1, max_length=128)
    expression: str = Field(default="", max_length=16_384)
    returns_series: list[float] = Field(default_factory=list)
    submitted_at: datetime | str | None = None
    status: str = "SUBMITTED"


@dataclass(frozen=True)
class CorrelationCheckResult:
    """Result of an offline time-series correlation check against SignalCorrelationMemory."""

    candidate_id: str = "candidate"
    is_decorrelated: bool = True
    matched_alpha_id: str | None = None
    correlation_score: float = 0.0
    reason: str = ""

    @property
    def max_correlation(self) -> float:
        return self.correlation_score

    @property
    def correlated_alpha_id(self) -> str | None:
        return self.matched_alpha_id
