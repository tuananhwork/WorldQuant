"""_GenerationPass phase methods: base."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any, Callable, Literal, Sequence

from brain_research.application.generation.models import (
    GenerationRequest,
)
from brain_research.application.pipeline_feasibility import ExpressionFeasibilityGate
from brain_research.domain.models import AlphaCandidate, CandidateExperiment
from brain_research.domain.models_research import ExpressionCoverage, ResearchPacket
from brain_research.llm_contracts.generation import (
    AlphaGenerationInput,
    AlphaGenerationTask,
)

if TYPE_CHECKING:
    from typing import Sequence

    from brain_research.application.generation.feedback import FieldClusterAnalysis
    from brain_research.application.generation.generator import AlphaGenerator
    from brain_research.application.pipeline_feasibility_check import (
        ExpressionGateResult,
    )
    from brain_research.domain.alpha import ExpressionValidation
    from brain_research.domain.alpha_default_catalog import CatalogField
    from brain_research.llm_contracts.generation.schemas import GeneratedAlphaBatch
if TYPE_CHECKING:
    from brain_research.application.pipeline_feasibility_check import (
        ExpressionGateResult,
    )
    from brain_research.domain.memory import ResearchMemory
    from brain_research.domain.models import CandidateExperiment
    from brain_research.domain.models_research import (
        FieldIntentMap,
        ResearchPacket,
    )

logger = logging.getLogger(__name__)


class _GenerationPassBase:
    _: list[str]
    abstract_grammar_section: str
    active_card: str | None
    active_hyp_id: str | None
    active_policy: str | None
    actual_packet: ResearchPacket
    allocation_candidate_fields: list[str]
    allocation_contract: dict[str, Any]
    allocation_contract_data: dict[str, Any]
    allocation_contract_section: str
    allocation_diagnostics: list[dict[str, str]]
    allowed_context_fields: set[str]
    ast_distance_constraints: tuple[float, float] | None
    b: str
    binding: str
    binding_is_supported: bool
    bindings: str | None
    cand_hyp: str | None
    cand_id: str
    candidate: AlphaCandidate
    candidates: list[AlphaCandidate]
    canonical_card: str | None
    canonical_group_fields: frozenset[str]
    canonical_market_fields: set[str]
    card: str | None
    cartography: str | None
    cartography_section: str
    cat_field: CatalogField | None
    cat_field_categories: list[str]
    cat_key: str
    cat_op_categories: list[str]
    catalog_field_categories: dict[str, set[str]]
    catalog_group_fields: set[str]
    catalog_meta_parts: list[str]
    catalog_meta_section: str
    catalog_op_families: dict[str, set[str]]
    category_inferred: str | None
    cats_str: str
    clean_excluded: list[str]
    clean_pkt: str
    cleaned_alloc: list[str]
    combined_topic: str
    compat_dict: dict[str, Any]
    compat_score: int | None
    compatibility: dict[str, Any]
    concentration_guard_section: str
    concept_mapping_section: str
    concept_mappings: dict[str, list[str]]
    context_snapshot_hash: str | None
    contract_fields: list[str]
    corr_data: list[dict[str, Any]] | list[Any] | Any | None
    correlation_section: str
    cov: float
    curated_groups: list[str]
    decay_val: str
    default_min_cov: float
    delta_items: list[str]
    diagnostic_culprits: list[str] | None
    diagnostic_sample_limit: int
    dir_str: str
    dynamic_exploration_section: str
    effective_direction: Literal["POSITIVE", "NEGATIVE", "NEUTRAL"]
    effective_excluded: list[str]
    effective_lower: set[str]
    effective_temperature: float
    enforce_context_fields: bool
    entropy: str
    event_allocation_fields: list[str]
    evidence_section: str
    excluded_expressions: list[str] | None
    excluded_field_names: list[str] | set[str] | None
    exhaustion_analysis: FieldClusterAnalysis
    exhaustion_map_section: str
    expression_coverage: ExpressionCoverage | None
    external_simulation: bool
    failure_context: str | None
    failure_context_section: str
    fc: str | None
    fc_code: str | None
    fc_delta: str | None
    fc_deltas_dict: dict[str, Any]
    fc_lines: list[str]
    fc_obs: str | None
    fc_obs_dict: dict[str, Any]
    fc_thresh: str | None
    feasibility_gate_cls: type[Any]
    feedback_section: str
    field_intent_map: FieldIntentMap | None
    field_specs_data: dict[str, Any]
    filtered_custom: list[str] | None
    fp: str
    gate: ExpressionGateResult
    gate_mode: str
    gen_input: AlphaGenerationInput
    has_missing_mandatory: bool
    has_options_risk: bool
    historical_expression: str
    historical_expressions: list[str]
    historical_fingerprints: set[str]
    historical_structural_fingerprints: set[str]
    historical_validation: ExpressionValidation
    horizon_guidance: str
    hygienic_valid_exprs: list[str]
    hypothesis_id: str | None
    incompatible_names: str
    incompatible_required_intent_fields: list[str]
    index: int
    intent: str | None
    intent_bindings: list[str]
    intent_contract_instruction: str
    intent_contract_lines: list[str]
    intent_contract_section: str
    intent_map: FieldIntentMap | None
    intent_map_is_authoritative: bool
    intent_map_status: str
    is_catalog_supported: bool
    is_evt: bool
    is_exploitation: bool
    is_f_sparse: bool
    is_matching_scope: bool
    is_pure_liq: bool
    is_supported: bool | None
    known_correlations: list[dict[str, Any]] | list[Any] | Any | None
    kwargs: dict[str, Any]
    lineage_id: str
    mandatory: dict[str, Any]
    mapped: FieldIntentMap | None
    mapping_kind: str | None
    mapping_lines: list[str]
    max_prompt_cap: int
    memory: ResearchMemory | None
    meta: CatalogField | None
    missing: str
    mode: str
    mutation_targets: list[str] | None
    neg_directives: list[str]
    negative_constraints: str | list[str] | None
    nesting_depth: int
    norm_expr: str
    novel_provider_exprs: list[str]
    obs_items: list[str]
    options_risk_fields: list[str]
    options_safeguard_section: str
    packet: ResearchPacket | GenerationRequest
    parallel_count: int
    parent_candidate: AlphaCandidate | CandidateExperiment | dict[str, Any] | None
    parent_item: AlphaCandidate | CandidateExperiment | dict[str, Any] | Any | None
    parent_telemetry_section: str
    polarity_directive: str
    policy: str | None
    pre_field_intent_map: FieldIntentMap | None
    pre_req_fields: list[str]
    prior_experiments: Sequence[CandidateExperiment] | None
    prompt_contract_fields: list[str]
    prompt_field_set: set[str]
    prompt_field_set_lower: set[str]
    prompt_hash: str
    prompt_meta: dict[str, Any]
    quarantined_fields: str | None
    raw_concept_mappings: str | None
    raw_custom: object | None
    raw_d: str | None
    raw_direction: str | None
    raw_expr: str
    raw_expressions: list[str]
    raw_field_specs: str | None
    raw_keywords: list[str]
    raw_packet_id: str | None
    raw_prompt_field_set: set[str]
    raw_select: str | None
    raw_selected_prompt_fields: list[str]
    raw_sim_settings: str | None
    raw_specs: dict[str, Any]
    raw_status: str | None
    reflection_directives: list[str] | None
    regime: str | None
    regular_allocation_candidate_fields: list[str]
    regular_allocation_fields: set[str]
    regular_prompt_contract_fields: set[str]
    regular_required_intent_fields: set[str]
    rejected: list[str]
    rejection_diagnostics: list[dict[str, str]]
    rejection_reasons: dict[str, int]
    remediation_section: str
    req: GenerationRequest
    required_intent_fields: list[str]
    resolved: list[str]
    resolved_regular: list[str]
    response: GeneratedAlphaBatch
    response_hypothesis_id: str | None
    response_lineage: str | None
    result: ExpressionGateResult
    runtime_env_section: str
    safe_ctx_hash: str | None
    safe_hyp_id: str | None
    safe_keywords: list[str]
    safe_lin_id: str | None
    safe_packet_id: str | None
    safe_refl_directives: list[str]
    seen: set[str]
    seen_raw_fingerprints: set[str]
    select_prompt_fields_fn: Callable[..., Any]
    selected: str | None
    selected_exprs: list[str]
    semantic_gate: ExpressionFeasibilityGate | None
    semantically_admitted: list[str]
    short_horizon: bool
    sim_categories: str | None
    sim_delay: int | None
    sim_excluded_fields: list[str] | set[str] | None
    sim_keywords: str | None
    sim_min_cov: str
    sim_region: str
    sim_settings_dict: dict[str, Any]
    sim_universe: str
    sparse_fields: list[str]
    structural_fingerprint: str
    suffix: str
    system_inputs: dict[str, Any]
    system_prompt: str
    target_del: str
    target_h_days: int | None
    target_reg: str
    target_univ: str
    task: AlphaGenerationTask
    temperature: float | None
    topic: str | None
    topic_str: str
    total_prompt_str: str
    truncation_val: str
    unresolved_allocation_fields: list[str]
    unresolved_lower: set[str]
    usage_data: dict[str, Any]
    user_prompt: str
    user_prompt_parts: list[str]
    val: ExpressionValidation | None
    valid_unique_exprs: list[str]
    validation: ExpressionValidation
    vfr_field_list: list[str]
    visible_allocation_candidate_fields: list[str]

    def __init__(self, gen: "AlphaGenerator") -> None:
        self.gen = gen
        self.prompt_fields: Any
        self.prior: Any
        self.prior_cand: Any
        self.prior_candidate: Any
        self.prior_expression: Any
        self.p_hyp: Any
        self.p_expr: Any
