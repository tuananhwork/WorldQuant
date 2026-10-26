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
logger = logging.getLogger(__name__)


class _GenerationPassBase:
    _: list[str]
    abstract_grammar_section: str
    active_card: Any | None
    active_hyp_id: Any | None
    active_policy: Any | None
    actual_packet: ResearchPacket
    allocation_candidate_fields: list[str]
    allocation_contract: Any | dict[Any, Any]
    allocation_contract_data: dict[Any, Any]
    allocation_contract_section: str
    allocation_diagnostics: list[dict[str, str]]
    allowed_context_fields: set[str]
    ast_distance_constraints: tuple[float, float] | None
    b: Any
    binding: Any
    binding_is_supported: bool
    bindings: Any | None
    cand_hyp: Any | None
    cand_id: str
    candidate: AlphaCandidate
    candidates: list[AlphaCandidate]
    canonical_card: Any | None
    canonical_group_fields: frozenset[str]
    canonical_market_fields: set[str]
    card: Any | None
    cartography: Any | None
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
    compat_dict: dict[Any, Any]
    compat_score: Any | None
    compatibility: dict[Any, Any]
    concentration_guard_section: str
    concept_mapping_section: str
    concept_mappings: dict[str, list[str]]
    context_snapshot_hash: Any | None
    contract_fields: list[str]
    corr_data: list[dict[str, Any]] | list[Any] | Any | None
    correlation_section: str
    cov: Any | float
    curated_groups: Any | list[Any]
    decay_val: str
    default_min_cov: float
    delta_items: list[str]
    diagnostic_culprits: list[str] | None
    diagnostic_sample_limit: int
    dir_str: Any | str
    dynamic_exploration_section: str
    effective_direction: Literal["POSITIVE", "NEGATIVE", "NEUTRAL"]
    effective_excluded: list[Any]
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
    failure_context: Any | None
    failure_context_section: str
    fc: Any | None
    fc_code: Any | None
    fc_delta: Any | None
    fc_deltas_dict: Any | dict[Any, Any]
    fc_lines: list[str]
    fc_obs: Any | None
    fc_obs_dict: Any | dict[Any, Any]
    fc_thresh: Any | None
    feasibility_gate_cls: Any
    feedback_section: str
    field_intent_map: Any | None
    field_specs_data: dict[Any, Any]
    filtered_custom: list[str] | None
    fp: str
    gate: Any | ExpressionGateResult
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
    hypothesis_id: Any | None
    incompatible_names: str
    incompatible_required_intent_fields: list[str]
    index: int
    intent: Any | None
    intent_bindings: list[Any]
    intent_contract_instruction: str
    intent_contract_lines: list[str]
    intent_contract_section: str
    intent_map: Any | None
    intent_map_is_authoritative: bool
    intent_map_status: str
    is_catalog_supported: bool
    is_evt: bool
    is_exploitation: bool
    is_f_sparse: bool
    is_matching_scope: bool
    is_pure_liq: bool
    is_supported: Any | None
    known_correlations: list[dict[str, Any]] | list[Any] | Any | None
    kwargs: dict[str, Any]
    lineage_id: Any | str
    mandatory: Any
    mapped: Any | None
    mapping_kind: Any | None
    mapping_lines: list[str]
    max_prompt_cap: int
    memory: Any | None
    meta: CatalogField | None
    missing: str
    mode: Any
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
    policy: Any | None
    pre_field_intent_map: Any | None
    pre_req_fields: list[str]
    prior_experiments: Sequence[CandidateExperiment] | None
    prompt_contract_fields: list[str]
    prompt_field_set: set[str]
    prompt_field_set_lower: set[str]
    prompt_hash: str
    prompt_meta: dict[str, Any]
    quarantined_fields: Any | None
    raw_concept_mappings: Any | None
    raw_custom: Any | None
    raw_d: Any | None
    raw_direction: Any | None
    raw_expr: str
    raw_expressions: list[str]
    raw_field_specs: Any | None
    raw_keywords: Any | list[Any]
    raw_packet_id: Any | None
    raw_prompt_field_set: set[str]
    raw_select: Any | None
    raw_selected_prompt_fields: list[Any]
    raw_sim_settings: Any | None
    raw_specs: Any | dict[Any, Any]
    raw_status: Any | None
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
    response_hypothesis_id: Any | None
    response_lineage: Any | None
    result: Any | ExpressionGateResult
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
    selected: Any | None
    selected_exprs: list[str]
    semantic_gate: ExpressionFeasibilityGate | None
    semantically_admitted: list[str]
    short_horizon: bool
    sim_categories: Any | None
    sim_delay: Any | None
    sim_excluded_fields: list[str] | set[str] | Any | None
    sim_keywords: Any | None
    sim_min_cov: Any
    sim_region: Any | str
    sim_settings_dict: dict[str, Any]
    sim_universe: Any | str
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
    usage_data: dict[Any, Any]
    user_prompt: str
    user_prompt_parts: list[str]
    val: Any | None
    valid_unique_exprs: list[str]
    validation: ExpressionValidation
    vfr_field_list: list[Any]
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
