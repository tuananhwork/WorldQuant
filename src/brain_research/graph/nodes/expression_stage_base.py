"""Expression stage base: _ExpressionGenerationStageBase."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from brain_research.agents.alpha_agent import AlphaAgent
from brain_research.application.generation import (
    AlphaGenerator,
    GenerationRequest,
)
from brain_research.application.pipeline_feasibility import ExpressionFeasibilityGate
from brain_research.application.pipeline_intent_mapper import FieldIntentMapper
from brain_research.domain.alpha import ExpressionCompiler
from brain_research.domain.models import AlphaCandidate
from brain_research.domain.models_research import (
    CanonicalHypothesisCard,
    MappingKind,
    ResearchGoal,
    ResearchHypothesis,
    ResearchPacket,
)
from brain_research.domain.run_state import (
    GraphState,
    GraphStateModel,
)

if TYPE_CHECKING:
    from brain_research.application.generation.models import GenerationRequest
    from brain_research.application.pipeline_feasibility import (
        ExpressionFeasibilityGate,
    )
    from brain_research.application.pipeline_feasibility_check import (
        ExpressionGateResult,
    )
    from brain_research.application.pipeline_intent_mapper import FieldIntentMapper
    from brain_research.domain.alpha import ExpressionCompiler, ExpressionValidation
    from brain_research.domain.alpha_default_catalog import CatalogField
    from brain_research.domain.cartography import FactorCartography
    from brain_research.domain.evaluation_submission import EvaluationPolicy
    from brain_research.domain.memory import ResearchMemory
    from brain_research.domain.models import AlphaCandidate, CandidateExperiment
    from brain_research.domain.models_research import (
        CanonicalHypothesisCard,
        FieldIntentMap,
        MappingKind,
        PipelineV2Mode,
        ResearchFinding,
        ResearchGoal,
        ResearchHypothesis,
        ResearchPacket,
    )
    from brain_research.llm_contracts.cartography.schemas import DataCartographyContract


if TYPE_CHECKING:
    from brain_research.application.pipeline_feasibility_check import (
        ExpressionGateResult,
    )
    from brain_research.domain.evaluation import EvaluationPolicy
    from brain_research.domain.memory import ResearchMemory
    from brain_research.domain.models import CandidateExperiment
    from brain_research.domain.models_research import (
        FieldIntentMap,
        ResearchHypothesis,
        ResearchPacket,
    )


class _ExpressionGenerationStageBase:
    active_evaluation_policy: EvaluationPolicy
    active_intent_map: FieldIntentMap | None
    allocation_candidate_fields: list[str]
    allocation_diagnostics: list[dict[str, Any]]
    auth_cands: list[tuple[CatalogField, MappingKind, float, str]]
    authoritative_scope_fields: list[str]
    blocked_cand: AlphaCandidate
    blocked_reason: str
    bounded_excluded: list[str]
    budget_usage: dict[str, float]
    c_fields: str | None
    c_name: str | None
    can_simulate: bool
    cand_goal: ResearchGoal
    cand_obj: AlphaCandidate
    cand_pnl_val: float
    cand_sharpe_val: float
    candidate_hyp: ResearchHypothesis
    candidates: list[AlphaCandidate]
    card_intents: list[str]
    cartography_obj: DataCartographyContract | FactorCartography | None
    cleaned_excluded: list[str]
    compiler: ExpressionCompiler
    cost_budget: float
    cov_result: ExpressionGateResult
    curr_hyp_id: str | None
    current_hyp_obj: ResearchHypothesis | None
    diag_culprits: list[str]
    dir_str: str
    dynamic_temp: float
    effective_mode: PipelineV2Mode
    error_code: str
    error_message: str
    eval_metrics_map: dict[str, float]
    event_type: str
    excluded_field_names: list[str]
    expected_context: str
    expr: str
    extracted_concept_mappings: dict[str, list[str]]
    field_obj: CatalogField
    fname: str
    force_subspace: bool
    gate: ExpressionFeasibilityGate
    gen_hyp: str
    gen_req: GenerationRequest
    generation_constraints: list[str]
    has_cartographer_fields: bool
    historical_exclusion_count: int
    hyp_card: CanonicalHypothesisCard | None
    hyp_cats: list[str]
    hyp_descs: list[str]
    hyp_kws: list[str]
    incompatible_required_intent_fields: list[str]
    is_fallback_batch: bool
    is_infra_error: bool
    is_unsupported_intent_gate: bool
    last_coverage_result: str
    latest_finding: ResearchFinding
    map_reasons: list[str]
    map_status: str
    mapped: FieldIntentMap | None
    memory_obj: ResearchMemory | None
    mode: str
    new_card: CanonicalHypothesisCard | None
    new_intent_map: FieldIntentMap | None
    new_packet: ResearchPacket | None
    norm_direction: str
    parent_candidate: AlphaCandidate | dict[str, Any] | CandidateExperiment | None
    passed_coverage_result: str
    passed_idx: int | None
    pop_res: dict[str, Any] | None
    popped_hyp: ResearchHypothesis | None
    popped_prompt_fields: list[str]
    prompt_hash: str
    prompt_model: str
    q_item: dict[str, Any]
    queue_payload: list[dict[str, Any]]
    raw_cands: list[tuple[CatalogField, MappingKind, float, str]]
    raw_del: str
    raw_direction: str
    raw_rejection_reasons: dict[str, Any]
    rebound_candidates: list[AlphaCandidate]
    refl_directives: list[str]
    regular_inputs_only: bool
    rejection_diagnostics: list[dict[str, Any]]
    rejection_reasons: dict[str, int]
    remaining_queue: list[AlphaCandidate]
    req_fields_set: set[str]
    required_intent_fields: list[str]
    scoped_hyp: ResearchHypothesis
    selected_prompt_fields: list[str]
    status_val: str
    supported_intents_count: int
    target_cats: list[str]
    target_del: int
    target_descs: list[str]
    target_kws: list[str]
    target_reg: str
    target_univ: str
    temp_mapper: FieldIntentMapper
    token_budget: int
    total_cost: float
    total_intents_count: int
    total_tokens: float
    unresolved_allocation_fields: list[str]
    unsupp_hyp: ResearchHypothesis
    unsupp_output: GraphState
    unsupp_remaining_queue: list[dict[str, Any]]
    updated_contract: dict[str, Any]
    updated_hyp: ResearchHypothesis
    updated_hyps_list: list[ResearchHypothesis]
    updated_pkt: ResearchPacket
    v: ExpressionValidation
    val: ExpressionValidation
    valid_cand: AlphaCandidate
    valid_queue: list[AlphaCandidate]
    validation: ExpressionValidation

    def __init__(
        self, generator: AlphaGenerator | None, alpha_agent: AlphaAgent | None
    ) -> None:
        self.generator = generator
        self.alpha_agent = alpha_agent
        self.generated: Any = None
        self.rejected: list[Any] = []
        self.bound_candidate: AlphaCandidate | None = None
        self.state: GraphState
        self.packet_to_use: ResearchPacket
        self.cand_packet: ResearchPacket
        self.cand_card: CanonicalHypothesisCard
        self.cand_intent_map: Any
        self.current: GraphStateModel
        self.output: GraphState
        self.blocked: GraphState
