"""Schemas for the Strategist Reflection and Decision LLM Task (ADR-197)."""

from __future__ import annotations

from enum import Enum
from typing import Any

from pydantic import Field

from brain_research.llm_contracts.base import StrictContractModel
from brain_research.llm_contracts.constraints import PolicyRequirements


class StrategicDecisionType(str, Enum):
    """High-level strategic path selected by the LLM Strategist."""

    DEEP_REFINE = "DEEP_REFINE"
    ORTHOGONAL_PIVOT = "ORTHOGONAL_PIVOT"
    EXPLORATION_JUMP = "EXPLORATION_JUMP"
    CONTINUE_HYPOTHESIS = "CONTINUE_HYPOTHESIS"
    NEW_HYPOTHESIS = "NEW_HYPOTHESIS"
    REMAP_FIELDS = "REMAP_FIELDS"
    PROMOTE = "PROMOTE"
    ABANDON = "ABANDON"


class CandidateDispositionType(str, Enum):
    """Actionable disposition assigned to each candidate in a batch by the LLM Strategist."""

    PROMOTE = "PROMOTE"
    REFINE = "REFINE"
    DISCARD = "DISCARD"


class StrategicDirective(StrictContractModel):
    """Actionable guidance for mathematical alpha formula engineering."""

    action: str = Field(description="Actionable guidance for formula engineering")
    intended_improvement: str = Field(
        description="Target metric to improve, e.g. Sharpe, Turnover, Margin"
    )


class CandidateBatchDisposition(StrictContractModel):
    """Specific disposition decision for a candidate within the evaluated batch."""

    candidate_id: str = Field(description="ID of the evaluated candidate")
    disposition: CandidateDispositionType = Field(
        default=CandidateDispositionType.DISCARD,
        description="Strategic disposition (PROMOTE, REFINE, or DISCARD)",
    )


class SynthesisReflectionDecision(StrictContractModel):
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
        description="Autonomous disposition for each individual candidate in the evaluated batch",
    )
    quarantined_concept_fields: list[str] = Field(
        default_factory=list,
        description="Fields causing persistent bottlenecks (e.g. low sub-universe coverage) to be replaced by Cartographer",
    )


class StrategistInput(StrictContractModel):
    """Strict typed input contract for the Strategist Reflection LLM Task."""

    candidate_id: str
    expression: str
    hypothesis_id: str | None = None
    hypothesis_statement: str | None = None
    factor_category: str | None = None
    simulation_scorecard: dict[str, Any] = Field(default_factory=dict)
    failed_checks_and_cues: list[Any] = Field(default_factory=list)
    lineage_experiment_history: list[dict[str, Any]] = Field(default_factory=list)
    differential_lineage_contrast: dict[str, Any] | None = None
    current_batch_candidates: list[dict[str, Any]] = Field(default_factory=list)
    recent_research_findings: list[Any] = Field(default_factory=list)
    allowed_operators: list[str] = Field(default_factory=list)
    thematic_fields: list[str] = Field(default_factory=list)
    grouping_fields: list[str] = Field(default_factory=list)
    all_policy_checks_passed: bool = False
    promotion_guidance: str | None = None
    policy: PolicyRequirements | None = None
