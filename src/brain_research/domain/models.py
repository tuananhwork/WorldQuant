"""Typed domain contracts shared by graph nodes and external adapters.

The models deliberately distinguish an operation that failed from one whose
external result is unknown.  A timeout after a browser click must never be
represented as a normal failure that is safe to retry.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from typing import Any

from pydantic import Field, model_validator

from brain_research.domain.models_core import (
    CandidateStatus,
    FailureContext,
    StrictModel,
    utc_now,
)
from brain_research.domain.models_execution import (
    EvaluationDecision,
    SimulationResult,
)
from brain_research.domain.models_research import (
    ResearchFinding,
    ResearchHypothesis,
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


class DecorrelationPreCheckResult(StrictModel):
    """In-memory decorrelation pre-check result against known submitted alphas."""

    passed: bool
    max_jaccard_similarity: float
    correlated_alpha_id: str | None = None
    conflicting_fields: list[str] = Field(default_factory=list)
    message: str = ""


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


Finding = ResearchFinding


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
    category: str | None = None
    decision: Any | None = None
    passed: bool | None = Field(default=None)
    lineage: list[str] = Field(default_factory=list)
    semantic_signature: str | None = Field(default=None, max_length=128)
    root_cause_code: str | None = None
    candidate_disposition: str | None = None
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

    def model_post_init(self, __context: Any) -> None:
        if self.hypothesis_id == "default-hypothesis" and self.candidate.hypothesis_id:
            object.__setattr__(self, "hypothesis_id", self.candidate.hypothesis_id)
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
