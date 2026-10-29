"""LangGraph state schema and boundary validation."""

from __future__ import annotations

import hashlib
import logging
import os
from datetime import datetime
from typing import Any, NotRequired, TypedDict

from pydantic import Field, field_validator

from brain_research.domain.alpha_default_catalog import BrainCatalog
from brain_research.domain.evaluation import DiagnosticReport
from brain_research.domain.evaluation_submission import EvaluationPolicy
from brain_research.domain.manager import ResearchAllocation, ResearchBudget
from brain_research.domain.memory import ResearchMemory
from brain_research.domain.models import (
    AlphaCandidate,
    CandidateExperiment,
    ExperimentDecision,
    ExperimentDirective,
    ExperimentPlan,
    ResearchDecision,
)
from brain_research.domain.models import TerminalSummary as DomainTerminalSummary
from brain_research.domain.models_core import (
    DEFAULT_SIMULATION_SETTINGS,
    AuditEvent,
    ExternalOperationStatus,
    FailureContext,
    PolicySnapshot,
    RunStatus,
    StrictModel,
    utc_now,
)
from brain_research.domain.models_execution import (
    EvaluationDecision,
    ExternalOperation,
    SimulationResult,
    SubmissionRecord,
    SubmissionRequest,
)
from brain_research.domain.models_research import (
    CanonicalHypothesisCard,
    ExpressionCoverage,
    FieldIntentMap,
    PipelineV2Mode,
    ResearchFinding,
    ResearchGoal,
    ResearchHypothesis,
    ResearchPacket,
)
from brain_research.domain.pipeline_mode import normalize_pipeline_mode
from brain_research.domain.portfolio_fit import PortfolioAssessment
from brain_research.domain.promotion import PromotionDecision
from brain_research.domain.readiness import CandidateReadinessDecision
from brain_research.domain.robustness_analysis import RobustnessReport
from brain_research.llm_contracts.cartography.schemas import DataCartographyContract

logger = logging.getLogger(__name__)


class GraphState(TypedDict, total=False):
    """JSON-serializable state persisted at every graph checkpoint."""

    run_id: str
    iteration_id: str
    random_seed: int
    selection_audit: list[dict[str, Any]]
    trace_context: dict[str, str]
    started_at: str
    candidate_id: str | None
    policy: dict[str, Any]
    policy_version: str
    source_manifest: list[str]
    prompt_model_version: str
    prompt_hash: str
    budget_usage: dict[str, float]
    simulation_count: int
    candidate: dict[str, Any] | None
    candidate_queue: list[dict[str, Any]]
    candidate_batch: list[dict[str, Any]]
    experiments: list[dict[str, Any]]
    simulation_settings: dict[str, str]
    adapter_mode: str
    catalog: dict[str, Any]
    evaluation_policy: dict[str, Any]
    workflow_mode: str
    research_topic: str
    next_candidate_queued: bool
    research_packet: dict[str, Any] | None
    screening_simulation: dict[str, Any] | None
    screening_evaluation: dict[str, Any] | None
    enable_screening: bool
    simulation: dict[str, Any] | None
    simulation_batch: list[dict[str, Any]]
    evaluation: dict[str, Any] | None
    batch_summary: list[dict[str, Any]]
    batch_count: int | None
    passing_count: int | None
    submission_request: dict[str, Any] | None
    submission: dict[str, Any] | None
    last_external_operation: dict[str, Any] | None
    status: str
    graph_status: str
    simulation_status: str | None
    extraction_status: str | None
    evaluation_status: str | None
    current_node: str
    errors: list[str]
    audit_events: list[dict[str, Any]]
    research_goal: dict[str, Any] | None
    current_hypothesis: dict[str, Any] | None
    hypotheses: list[dict[str, Any]]
    current_experiment: dict[str, Any] | None
    findings: list[dict[str, Any]]
    research_memory: dict[str, Any]
    experiment_plan: dict[str, Any] | None
    research_decision: str | None
    research_decision_reason: str | None
    research_allocation: dict[str, Any] | None
    allocation_contract: dict[str, Any]
    research_budget: dict[str, Any] | None
    optimization_report: dict[str, Any] | None
    optimizer_trials: list[dict[str, Any]]
    harvested_candidate_ids: list[str]
    robustness_report: dict[str, Any] | None
    portfolio_assessment: dict[str, Any] | None
    promotion_decision: dict[str, Any] | None
    candidate_readiness: dict[str, Any] | None
    diagnostic_report: dict[str, Any] | None
    reflection_feedback: str | None
    static_validation_failed: bool
    consecutive_duplicates: int
    consecutive_jump_failures: int
    excluded_expressions: list[str]
    dedup_consecutive_failures: int
    dynamic_temperature: float
    reflection_directives: list[str]
    diagnostic_culprits: list[str]
    selected_prompt_fields: list[str]
    data_cartography_contract: dict[str, Any] | None
    cartography_context_hash: str | None
    excluded_field_names: list[str]
    quarantined_fields: list[str]
    failure_context: dict[str, Any] | None
    # Additive v2 contract state. Legacy checkpoints simply omit these keys.
    hypothesis_card: dict[str, Any] | None
    field_intent_map: dict[str, Any] | None
    intent_field_hints: dict[str, list[str]]
    expression_coverage: dict[str, Any] | None
    experiment_directive: dict[str, Any] | None
    terminal_summary: dict[str, Any] | None
    pipeline_v2_mode: str
    hypothesis_queue: NotRequired[list[dict[str, Any]]]
    parent_candidate: NotRequired[dict[str, Any] | None]
    peak_candidate_rollback_attempts: NotRequired[dict[str, int]]
    motif_attempts: NotRequired[dict[str, int]]
    rejection_reasons: NotRequired[list[str]]
    batch_overview: NotRequired[list[dict[str, Any]]]
    best_composite_score: NotRequired[float | None]
    self_correlation: NotRequired[float | None]


MAX_STATE_AUDIT_EVENTS: int = 40
MAX_STATE_EXPERIMENTS: int = 20
MAX_STATE_HYPOTHESES: int = 20
MAX_STATE_FINDINGS: int = 20
MAX_STATE_ERRORS: int = 20
MAX_PAYLOAD_STR_LEN: int = 1024
MAX_PAYLOAD_LIST_ITEMS: int = 20


class TerminalSummary(DomainTerminalSummary):
    """Graph-level terminal fields needed to resume an unresolved run."""

    queue_remaining: int = Field(default=0, ge=0)
    resumable: bool = False


def pipeline_mode_for_run(
    run_id: str, configured: str | PipelineV2Mode | None = None
) -> PipelineV2Mode:
    """Resolve rollout mode, assigning exactly 10 percent of canary runs."""

    raw = (
        configured
        if configured is not None
        else os.getenv("WQB_ALPHA_PIPELINE_V2_MODE", "shadow")
    )
    mode = PipelineV2Mode(normalize_pipeline_mode(raw))
    if mode is not PipelineV2Mode.CANARY:
        return mode
    bucket = int(hashlib.sha256(run_id.encode("utf-8")).hexdigest()[:8], 16) % 100
    return PipelineV2Mode.CANARY if bucket < 10 else PipelineV2Mode.SHADOW


def _scoped_terminal_records(
    state: "GraphStateModel", hypothesis_id: str | None, candidate_id: str | None
) -> tuple[list[Any], Any, Any]:
    """Experiments, simulation and submission restricted to the active hypothesis/candidate."""
    scoped_experiments = [
        experiment
        for experiment in state.experiments
        if (hypothesis_id is None or experiment.hypothesis_id == hypothesis_id)
        and (candidate_id is None or experiment.candidate.candidate_id == candidate_id)
    ]
    scoped_candidate_ids = {item.candidate.candidate_id for item in scoped_experiments}
    if candidate_id:
        scoped_candidate_ids.add(candidate_id)
    simulation = state.simulation
    if (
        simulation
        and (hypothesis_id or candidate_id)
        and simulation.candidate_id not in scoped_candidate_ids
    ):
        simulation = None
    submission = state.submission
    if (
        submission
        and (hypothesis_id or candidate_id)
        and submission.candidate_id not in scoped_candidate_ids
    ):
        submission = None
    return scoped_experiments, simulation, submission


def _simulation_metrics_completeness(simulations: list[Any]) -> str:
    """Metric completeness label over the successful simulations."""
    successful = [
        item for item in simulations if item.status == ExternalOperationStatus.SUCCEEDED
    ]
    if not successful or not all(
        bool(item.metrics) and bool(item.metric_sets) for item in successful
    ):
        return "unknown"
    return (
        "AUTHORITATIVE_HOLDOUT_DERIVED"
        if any(item.holdout_is_derived for item in successful)
        else "COMPLETE"
    )


def _terminal_identity(
    state: "GraphStateModel", latest_experiment: Any
) -> tuple[str | None, str | None]:
    """Hypothesis id and card hash for the summary, falling back to the latest experiment."""
    hypothesis_id: str | None
    if state.current_hypothesis is not None:
        hypothesis_id = state.current_hypothesis.hypothesis_id
    elif latest_experiment is not None and latest_experiment.hypothesis_id:
        hypothesis_id = latest_experiment.hypothesis_id
    else:
        hypothesis_id = (
            state.hypothesis_card.hypothesis_id if state.hypothesis_card else None
        )
    card_hash: str | None
    if state.hypothesis_card:
        card_hash = state.hypothesis_card.card_hash
    elif latest_experiment is not None and latest_experiment.candidate.card_hash:
        card_hash = latest_experiment.candidate.card_hash
    else:
        card_hash = None
    return hypothesis_id, card_hash


def make_terminal_summary(
    state: "GraphStateModel",
    *,
    terminal_gate: str,
    terminal_reason: str,
    candidate_disposition: str | None = None,
    decision: str | None = None,
    simulation_attempted: bool | None = None,
    simulation_status: str | None = None,
    evaluation_status: str | None = None,
    field_gate_status: str | None = None,
    metrics_completeness: str = "unknown",
    submission_attempted: bool | None = None,
    submission_status: str | None = None,
    queue_remaining: int | None = None,
    resumable: bool | None = None,
) -> TerminalSummary:
    """Build a complete, non-ambiguous terminal summary for trace/checkpoint use."""

    hypothesis_id = (
        state.current_hypothesis.hypothesis_id
        if state.current_hypothesis
        else state.hypothesis_card.hypothesis_id
        if state.hypothesis_card
        else None
    )
    candidate_id = state.candidate.candidate_id if state.candidate else None
    scoped_experiments, simulation, submission = _scoped_terminal_records(
        state, hypothesis_id, candidate_id
    )
    latest_experiment = scoped_experiments[-1] if scoped_experiments else None
    experiment_simulations = [
        experiment.simulation
        for experiment in scoped_experiments
        if experiment.simulation is not None
    ]
    experiment_evaluations = [
        experiment.evaluation
        for experiment in scoped_experiments
        if experiment.evaluation is not None
    ]
    aggregate_simulation = simulation or (
        latest_experiment.simulation if latest_experiment is not None else None
    )
    aggregate_evaluation = (state.evaluation if simulation else None) or (
        latest_experiment.evaluation if latest_experiment is not None else None
    )
    if simulation_attempted is None:
        simulation_attempted = bool(simulation or experiment_simulations)
    if simulation_attempted and simulation_status is None:
        last_simulation = aggregate_simulation or (
            experiment_simulations[-1] if experiment_simulations else None
        )
        if last_simulation is not None:
            simulation_status = getattr(
                last_simulation.status, "value", last_simulation.status
            )
    if evaluation_status is None and simulation is not None and simulation_attempted:
        evaluation_status = state.evaluation_status
    if simulation_attempted and evaluation_status is None:
        last_evaluation = aggregate_evaluation or (
            experiment_evaluations[-1] if experiment_evaluations else None
        )
        if last_evaluation is not None:
            evaluation_status = "PASSED" if last_evaluation.passed else "FAILED"
    if metrics_completeness == "unknown" and simulation_attempted:
        metrics_completeness = _simulation_metrics_completeness(experiment_simulations)
    decision_value = getattr(state.research_decision, "value", state.research_decision)
    if queue_remaining is None:
        queue_remaining = len(state.candidate_queue)
    if resumable is None:
        resumable = queue_remaining > 0
    terminal_hypothesis_id, terminal_card_hash = _terminal_identity(
        state, latest_experiment
    )
    return TerminalSummary(
        terminal_gate=terminal_gate,
        terminal_reason=terminal_reason,
        hypothesis_id=terminal_hypothesis_id,
        card_hash=terminal_card_hash,
        field_gate_status=field_gate_status
        or (state.field_intent_map.status.value if state.field_intent_map else None),
        candidate_disposition=candidate_disposition
        or (state.candidate.status.value if state.candidate else "NO_CANDIDATE"),
        history_count=len(state.experiments),
        decision=decision or decision_value,
        simulation_attempted=simulation_attempted,
        simulation_status=simulation_status,
        evaluation_status=evaluation_status,
        metrics_completeness=metrics_completeness,
        submission_attempted=submission_attempted
        if submission_attempted is not None
        else submission is not None,
        submission_status=submission_status
        or (submission.status.value if submission else None),
        queue_remaining=queue_remaining,
        resumable=resumable,
    )


def _dedupe_list(items: list[Any]) -> list[Any]:
    """Deduplicate elements preserving order, handling unhashable types safely."""
    unique: list[Any] = []
    seen_hashable: set[Any] = set()
    for item in items:
        try:
            if item not in seen_hashable:
                seen_hashable.add(item)
                unique.append(item)
        except TypeError:
            if item not in unique:
                unique.append(item)
    return unique


def bound_list(items: list[Any], max_items: int) -> list[Any]:
    """Return at most ``max_items`` elements from the tail of ``items``."""
    if len(items) > max_items:
        return items[-max_items:]
    return items


def bound_errors(errors: list[str], max_items: int = MAX_STATE_ERRORS) -> list[str]:
    """Return non-redundant errors preserving order, capped at max_items."""
    unique_errors = _dedupe_list(errors)
    return bound_list(unique_errors, max_items)


def make_failure_context(
    state: "GraphStateModel",
    failure_code: str,
    *,
    observed_metrics: dict[str, float] | None = None,
    active_policy_thresholds: dict[str, float] | None = None,
    quality_flags: tuple[str, ...] = (),
) -> FailureContext:
    """Build immutable diagnostic lineage for a failed graph stage."""
    metrics = dict(observed_metrics or {})
    thresholds = dict(active_policy_thresholds or {})
    deltas = {
        name: metrics[name] - thresholds[name]
        for name in metrics.keys() & thresholds.keys()
    }
    return FailureContext(
        candidate_id=(
            state.candidate.candidate_id
            if state.candidate and state.candidate.candidate_id
            else "unknown-candidate"
        ),
        failure_code=failure_code,
        hypothesis_id=state.current_hypothesis.hypothesis_id
        if state.current_hypothesis
        else None,
        plan_id=state.experiment_plan.plan_id if state.experiment_plan else None,
        lineage_id=state.current_hypothesis.lineage_id
        if state.current_hypothesis
        else None,
        observed_metrics=metrics,
        active_policy_thresholds=thresholds,
        signed_deltas=deltas,
        quality_flags=quality_flags,
        prior_feedback_available=bool(
            state.reflection_directives or state.diagnostic_culprits
        ),
    )


def bound_payload_value(val: Any) -> Any:
    """Trim and bound individual payload value recursively."""
    if isinstance(val, str):
        if len(val) > MAX_PAYLOAD_STR_LEN:
            return val[:MAX_PAYLOAD_STR_LEN] + "...[truncated]"
        return val
    elif isinstance(val, list):
        bounded_items = [bound_payload_value(item) for item in val]
        unique_items = _dedupe_list(bounded_items)
        return bound_list(unique_items, MAX_PAYLOAD_LIST_ITEMS)
    elif isinstance(val, dict):
        return {k: bound_payload_value(v) for k, v in val.items()}
    return val


def bound_payload(payload: dict[str, Any]) -> dict[str, Any]:
    """Ensure audit event payload elements are strictly bounded and non-redundant."""
    return {k: bound_payload_value(v) for k, v in payload.items()}


def bound_state_dict(state: dict[str, Any]) -> dict[str, Any]:
    """Clamp list fields in a GraphState dictionary to prevent checkpoint bloat."""
    bounded = dict(state)
    if "audit_events" in bounded and isinstance(bounded["audit_events"], list):
        bounded["audit_events"] = bound_list(
            bounded["audit_events"], MAX_STATE_AUDIT_EVENTS
        )
    if "candidate_batch" in bounded and isinstance(bounded["candidate_batch"], list):
        bounded["candidate_batch"] = bound_list(
            bounded["candidate_batch"], MAX_STATE_EXPERIMENTS
        )
    if "simulation_batch" in bounded and isinstance(bounded["simulation_batch"], list):
        bounded["simulation_batch"] = bound_list(
            bounded["simulation_batch"], MAX_STATE_EXPERIMENTS
        )
    if "experiments" in bounded and isinstance(bounded["experiments"], list):
        bounded["experiments"] = bound_list(
            bounded["experiments"], MAX_STATE_EXPERIMENTS
        )
    if "hypotheses" in bounded and isinstance(bounded["hypotheses"], list):
        clamped_hyps = bound_list(bounded["hypotheses"], MAX_STATE_HYPOTHESES)
        for h in clamped_hyps:
            if isinstance(h, dict) and not h.get("target_concepts"):
                h.pop("target_concepts", None)
        bounded["hypotheses"] = clamped_hyps
    if "hypothesis_queue" in bounded and isinstance(bounded["hypothesis_queue"], list):
        if not bounded["hypothesis_queue"]:
            bounded.pop("hypothesis_queue", None)
        else:
            bounded["hypothesis_queue"] = bound_list(
                bounded["hypothesis_queue"], MAX_STATE_HYPOTHESES
            )
    if "findings" in bounded and isinstance(bounded["findings"], list):
        bounded["findings"] = bound_list(bounded["findings"], MAX_STATE_FINDINGS)
    if "errors" in bounded and isinstance(bounded["errors"], list):
        bounded["errors"] = bound_errors(bounded["errors"], MAX_STATE_ERRORS)
    if "reflection_directives" in bounded and isinstance(
        bounded["reflection_directives"], list
    ):
        bounded["reflection_directives"] = bound_list(
            _dedupe_list(bounded["reflection_directives"]), MAX_PAYLOAD_LIST_ITEMS
        )
    if "diagnostic_culprits" in bounded and isinstance(
        bounded["diagnostic_culprits"], list
    ):
        bounded["diagnostic_culprits"] = bound_list(
            _dedupe_list(bounded["diagnostic_culprits"]), MAX_PAYLOAD_LIST_ITEMS
        )
    if "excluded_field_names" in bounded and isinstance(
        bounded["excluded_field_names"], list
    ):
        bounded["excluded_field_names"] = bound_list(
            _dedupe_list(bounded["excluded_field_names"]), MAX_PAYLOAD_LIST_ITEMS
        )
    if "quarantined_fields" in bounded and isinstance(
        bounded["quarantined_fields"], list
    ):
        bounded["quarantined_fields"] = bound_list(
            _dedupe_list(bounded["quarantined_fields"]), MAX_PAYLOAD_LIST_ITEMS
        )
    return bounded


def adapt_legacy_checkpoint(state: GraphState | dict[str, Any]) -> dict[str, Any]:
    """Add v2 defaults to a legacy checkpoint without rewriting its history."""

    # Drop dynamic channels like branch:to:* before Pydantic model validation
    adapted = {k: v for k, v in state.items() if not str(k).startswith("branch:")}
    if not adapted.get("pipeline_v2_mode"):
        adapted["pipeline_v2_mode"] = PipelineV2Mode.ENFORCED.value
    if adapted.get("allocation_contract") is None:
        adapted["allocation_contract"] = {}
    if adapted.get("selected_prompt_fields") is None:
        adapted["selected_prompt_fields"] = []
    if not adapted.get("hypothesis_card"):
        raw_hypothesis = adapted.get("current_hypothesis")
        if isinstance(raw_hypothesis, dict) and raw_hypothesis.get("statement"):
            try:
                adapted["hypothesis_card"] = CanonicalHypothesisCard.from_hypothesis(
                    raw_hypothesis
                ).model_dump(mode="json")
            except Exception:
                # A legacy hypothesis may intentionally be incomplete.  Keep
                # it readable and let the new gate report the missing contract.
                logger.debug(
                    "Suppressed exception in adapt_legacy_checkpoint()", exc_info=True
                )
                pass
    return adapted


class GraphStateModel(StrictModel):
    """Pydantic view of ``GraphState`` used at node boundaries."""

    run_id: str = Field(min_length=1, max_length=128)
    iteration_id: str = Field(default="iteration-1", min_length=1, max_length=128)
    random_seed: int = 0
    selection_audit: list[dict[str, Any]] = Field(default_factory=list)
    trace_context: dict[str, str] | None = None
    started_at: datetime = Field(default_factory=utc_now)
    candidate_id: str | None = Field(default="candidate-fixture", max_length=128)
    policy: PolicySnapshot = Field(
        default_factory=lambda: PolicySnapshot(version="policy-fixture")
    )
    policy_version: str = "policy-fixture"
    source_manifest: list[str] = Field(default_factory=list)
    prompt_model_version: str = "unknown"
    prompt_hash: str = ""
    budget_usage: dict[str, float] = Field(default_factory=dict)
    simulation_count: int = Field(default=0, ge=0)
    candidate: AlphaCandidate | None = Field(
        default_factory=lambda: AlphaCandidate(
            candidate_id="candidate-fixture",
            expression="rank(close)",
            fingerprint="fixture-fingerprint",
        )
    )
    candidate_queue: list[AlphaCandidate] = Field(default_factory=list)
    candidate_batch: list[AlphaCandidate] = Field(default_factory=list)
    experiments: list[CandidateExperiment] = Field(default_factory=list)
    simulation_settings: dict[str, str] = Field(
        default_factory=lambda: dict(DEFAULT_SIMULATION_SETTINGS)
    )
    adapter_mode: str = "fixture"
    catalog: BrainCatalog | None = None
    evaluation_policy: EvaluationPolicy = Field(
        default_factory=lambda: EvaluationPolicy(version="evaluation-fixture")
    )
    workflow_mode: str = "fixture"
    research_topic: str = ""
    next_candidate_queued: bool = False
    research_packet: ResearchPacket | None = None
    screening_simulation: SimulationResult | None = None
    screening_evaluation: EvaluationDecision | None = None
    enable_screening: bool = False
    simulation: SimulationResult | None = None
    simulation_batch: list[SimulationResult] = Field(default_factory=list)
    evaluation: EvaluationDecision | None = None
    batch_summary: list[dict[str, Any]] = Field(default_factory=list)
    batch_count: int | None = None
    passing_count: int | None = None
    submission_request: SubmissionRequest | None = None
    submission: SubmissionRecord | None = None
    last_external_operation: ExternalOperation | None = None
    status: RunStatus = RunStatus.RUNNING
    graph_status: str | None = None
    simulation_status: str | None = None
    extraction_status: str | None = None
    evaluation_status: str | None = None
    current_node: str = "START"
    errors: list[str] = Field(default_factory=list)
    audit_events: list[AuditEvent] = Field(default_factory=list)
    research_goal: ResearchGoal | None = None
    current_hypothesis: ResearchHypothesis | None = None
    hypotheses: list[ResearchHypothesis] = Field(default_factory=list)
    current_experiment: CandidateExperiment | None = None
    findings: list[ResearchFinding] = Field(default_factory=list)
    research_memory: ResearchMemory | dict[str, Any] = Field(default_factory=dict)
    experiment_plan: ExperimentPlan | None = None
    research_decision: ExperimentDecision | ResearchDecision | str | None = None
    research_decision_reason: str | None = None
    research_allocation: ResearchAllocation | None = None
    allocation_contract: dict[str, Any] = Field(default_factory=dict)
    research_budget: ResearchBudget | None = None
    optimization_report: dict[str, Any] | None = None
    # Simulated optimizer variants (bounded), persisted as candidate rows at cycle end.
    optimizer_trials: list[dict[str, Any]] = Field(default_factory=list)
    # Passed candidates already harvested (submit blocked by policy); never re-promoted.
    harvested_candidate_ids: list[str] = Field(default_factory=list)
    robustness_report: RobustnessReport | None = None
    portfolio_assessment: PortfolioAssessment | None = None
    promotion_decision: PromotionDecision | None = None
    candidate_readiness: CandidateReadinessDecision | None = None
    diagnostic_report: DiagnosticReport | None = None
    reflection_feedback: str | None = Field(default=None, max_length=4096)
    static_validation_failed: bool = False
    consecutive_duplicates: int = Field(default=0, ge=0)
    consecutive_jump_failures: int = Field(default=0, ge=0)
    excluded_expressions: list[str] = Field(default_factory=list)
    dedup_consecutive_failures: int = Field(default=0, ge=0)
    dynamic_temperature: float = Field(default=0.6, ge=0.0, le=2.0)
    reflection_directives: list[str] = Field(default_factory=list)
    diagnostic_culprits: list[str] = Field(default_factory=list)
    selected_prompt_fields: list[str] = Field(default_factory=list)
    data_cartography_contract: DataCartographyContract | None = None
    cartography_context_hash: str | None = None
    excluded_field_names: list[str] = Field(default_factory=list)
    quarantined_fields: list[str] = Field(default_factory=list)
    failure_context: FailureContext | None = None
    hypothesis_card: CanonicalHypothesisCard | None = None
    field_intent_map: FieldIntentMap | None = None
    # LLM-grounded catalog fields per normalized intent (empty list = grounded, none fit).
    intent_field_hints: dict[str, list[str]] = Field(default_factory=dict)
    expression_coverage: ExpressionCoverage | None = None
    experiment_directive: ExperimentDirective | None = None
    terminal_summary: TerminalSummary | None = None
    pipeline_v2_mode: PipelineV2Mode = PipelineV2Mode.ENFORCED
    hypothesis_queue: list[dict[str, Any]] = Field(default_factory=list)
    parent_candidate: AlphaCandidate | dict[str, Any] | None = None
    peak_candidate_rollback_attempts: dict[str, int] = Field(default_factory=dict)
    motif_attempts: dict[str, int] = Field(default_factory=dict)
    rejection_reasons: list[str] = Field(default_factory=list)
    batch_overview: list[dict[str, Any]] = Field(default_factory=list)
    best_composite_score: float | None = None
    self_correlation: float | None = None

    @field_validator("parent_candidate", mode="before")
    @classmethod
    def _validate_parent_candidate(cls, v: Any) -> Any:
        if isinstance(v, dict):
            try:
                valid_fields = AlphaCandidate.model_fields.keys()
                filtered = {k: val for k, val in v.items() if k in valid_fields}
                return AlphaCandidate.model_validate(filtered)
            except Exception:
                return v
        return v

    @classmethod
    def from_state(cls, state: GraphState | GraphStateModel) -> "GraphStateModel":
        """Validate a graph checkpoint/input at a node boundary."""
        if isinstance(state, GraphStateModel):
            return state
        return cls.model_validate(adapt_legacy_checkpoint(state))

    def to_state(self) -> GraphState:
        """Serialize the validated state into checkpoint-safe primitives."""

        return bound_state_dict(self.model_dump(mode="json"))  # type: ignore[return-value]


def initial_state(
    *,
    run_id: str = "run-fixture",
    iteration_id: str = "iteration-1",
    policy: PolicySnapshot | None = None,
    candidate: AlphaCandidate | None = None,
    candidate_batch: list[AlphaCandidate] | None = None,
    simulation_settings: dict[str, str] | None = None,
    workflow_mode: str = "fixture",
    random_seed: int = 0,
    started_at: datetime | None = None,
    pipeline_v2_mode: str | PipelineV2Mode | None = None,
    adapter_mode: str = "fixture",
    research_topic: str | None = None,
    parent_candidate: AlphaCandidate | dict[str, Any] | None = None,
    quarantined_fields: list[str] | None = None,
) -> GraphState:
    """Create a valid graph input for local runs and tests."""

    batch = list(candidate_batch) if candidate_batch else []
    effective_simulation_settings = dict(
        simulation_settings or DEFAULT_SIMULATION_SETTINGS
    )
    primary_candidate = candidate
    if primary_candidate is None and batch:
        primary_candidate = batch[0]
    elif primary_candidate is None:
        if workflow_mode == "autonomous" and adapter_mode == "direct_api":
            pending_key = hashlib.sha256(run_id.encode("utf-8")).hexdigest()[:12]
            primary_candidate = AlphaCandidate(
                candidate_id=f"candidate-pending-{pending_key}",
                expression="PENDING_GENERATION",
                fingerprint=f"pending-{pending_key}",
            )
        else:
            primary_candidate = AlphaCandidate(
                candidate_id="candidate-fixture",
                expression="rank(close)",
                fingerprint="fixture-fingerprint",
            )

    state = GraphStateModel(
        run_id=run_id,
        iteration_id=iteration_id,
        random_seed=random_seed,
        started_at=started_at or utc_now(),
        policy=policy or PolicySnapshot(version="policy-fixture"),
        candidate=primary_candidate,
        candidate_batch=batch,
        simulation_settings=effective_simulation_settings,
        adapter_mode=adapter_mode,
        workflow_mode=workflow_mode,
        research_topic=research_topic or "",
        pipeline_v2_mode=pipeline_mode_for_run(run_id, pipeline_v2_mode),
        parent_candidate=parent_candidate,
        quarantined_fields=list(quarantined_fields or []),
        research_budget=ResearchBudget(
            max_total_experiments=500,
            experiments_consumed=0,
            max_hypotheses=20,
            per_hypothesis_budget=25,
        ),
    )
    serialized = state.to_state()
    serialized["candidate_id"] = primary_candidate.candidate_id
    return serialized
