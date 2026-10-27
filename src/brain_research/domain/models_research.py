"""Models research: EvidenceQuality, ExpectedDirection, HorizonUnit, Horizon and related definitions."""

from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from typing_extensions import Self

from brain_research.domain.models_core import (
    FailureContext,
    StrictModel,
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
    topic: str | None = Field(default=None, max_length=128)
    category: str | None = Field(default=None, max_length=128)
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
        from brain_research.domain.intent_markers import _UNSUPPORTED_INTENT_MARKERS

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


def _project_falsification(
    raw: dict[str, Any], packet_data: dict[str, Any]
) -> tuple[list[str], list[FalsificationMetricThreshold]]:
    """Falsification criteria as readable text plus typed metric thresholds."""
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
    return criteria_text, thresholds


def _project_intents(
    raw: dict[str, Any], packet_data: dict[str, Any]
) -> tuple[list[Any], list[Any]]:
    """Required intents (first four) and the deduplicated allowed proxy intents."""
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
            list(raw.get("allowed_proxy_intents") or raw.get("target_proxies") or [])
            + raw_required[4:]
        )
    )
    return required, proxies


def _coerce_transferability(value: object) -> TransferabilityStatus:
    """Normalize a transferability status, defaulting to UNVERIFIED."""
    status = value or TransferabilityStatus.UNVERIFIED
    if isinstance(status, TransferabilityStatus):
        return status
    return TransferabilityStatus(str(status))


def _holding_horizon_days(raw: dict[str, Any]) -> int:
    """Holding horizon from ``holding_horizon_days`` or a ``horizon`` mapping (default 20)."""
    return int(
        raw.get("holding_horizon_days") or (raw.get("horizon") or {}).get("value", 20)
        if isinstance(raw.get("horizon"), dict)
        else raw.get("holding_horizon_days") or 20
    )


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
        criteria_text, thresholds = _project_falsification(raw, packet_data)
        direction = (
            raw.get("expected_direction")
            or packet_data.get("expected_direction")
            or ExpectedDirection.NULL
        )
        if isinstance(direction, dict):
            direction = direction.get("value", ExpectedDirection.NULL.value)
        required, proxies = _project_intents(raw, packet_data)
        hypothesis_id = str(
            raw.get("hypothesis_id")
            or packet_data.get("hypothesis_id")
            or "hypothesis-legacy"
        )
        lineage_id = str(
            raw.get("lineage_id") or packet_data.get("lineage_id") or hypothesis_id
        )
        status = _coerce_transferability(
            transferability_status or packet_data.get("transferability_status")
        )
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
            holding_horizon_days=_holding_horizon_days(raw),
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
    target_concepts: list[str] = Field(default_factory=list)
    target_data_descriptions: list[str] = Field(default_factory=list)
    target_field_descriptions: list[str] = Field(default_factory=list)
    target_atomic_concepts: list[str] = Field(default_factory=list)
    supporting_claim_ids: list[str] = Field(default_factory=list, max_length=8)
    target_intents: list[str] = Field(default_factory=list, max_length=8)
    assumptions: list[str] = Field(default_factory=list, max_length=8)
    card_hash: str | None = Field(default=None, max_length=64)
    anomaly_name: str | None = Field(default=None, max_length=512)
    source_citation: str | None = Field(default=None, max_length=512)
    category: str | None = None
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)

    @model_validator(mode="before")
    @classmethod
    def _sync_descriptions(cls, data: Any) -> Any:
        if isinstance(data, dict):
            legacy_key = "".join(["th", "eme"])
            if legacy_key in data:
                data = dict(data)
                val = data.pop(legacy_key)
                if not data.get("category") and val:
                    data["category"] = val
            # Sync target_concepts with legacy description lists
            raw_c = data.get("target_concepts")
            if isinstance(raw_c, list) and raw_c:
                clean_c = [str(x).strip() for x in raw_c if str(x).strip()]
                data["target_concepts"] = clean_c
                if not data.get("target_data_descriptions"):
                    data["target_data_descriptions"] = list(clean_c)
                if not data.get("target_atomic_concepts"):
                    data["target_atomic_concepts"] = list(clean_c)
            else:
                legacy = (
                    data.get("target_data_descriptions")
                    or data.get("target_atomic_concepts")
                    or data.get("target_field_descriptions")
                    or []
                )
                if isinstance(legacy, list) and legacy:
                    clean_legacy = [str(x).strip() for x in legacy if str(x).strip()]
                    data["target_concepts"] = list(clean_legacy)

            descs = data.get("target_field_descriptions")
            if descs and not data.get("target_data_descriptions"):
                data["target_data_descriptions"] = list(descs)
            if "target_atomic_concepts" in data:
                raw_atomic = data["target_atomic_concepts"]
                if isinstance(raw_atomic, list):
                    data["target_atomic_concepts"] = [
                        str(x).strip() for x in raw_atomic if str(x).strip()
                    ]
            elif data.get("target_data_descriptions"):
                data["target_atomic_concepts"] = list(data["target_data_descriptions"])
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
    category: str | None = None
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

    @model_validator(mode="before")
    @classmethod
    def _adapt_legacy_keys(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        legacy_key = "".join(["th", "eme"])
        if legacy_key in data:
            data = dict(data)
            legacy_val = data.pop(legacy_key)
            if not data.get("category") and legacy_val:
                data["category"] = legacy_val
        return data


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
