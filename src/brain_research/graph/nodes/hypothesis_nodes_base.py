"""Hypothesis nodes base: _HypothesisStageBase."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from brain_research.config import Settings
from brain_research.domain.memory import ResearchMemory
from brain_research.domain.models import AlphaCandidate
from brain_research.domain.models_research import (
    CanonicalHypothesisCard,
    PipelineV2Mode,
    ResearchClaim,
    ResearchFinding,
    ResearchGoal,
    ResearchHypothesis,
    ResearchPacket,
)
from brain_research.domain.run_state import (
    GraphState,
    GraphStateModel,
)
from brain_research.llm_contracts.hypothesis import (
    HypothesisFormulation,
    ResearchHypothesisBatch,
)

if TYPE_CHECKING:
    from brain_research.application.hypothesis_planning import EvidenceDossier
    from brain_research.application.pipeline_cards import CardParityResult
    from brain_research.application.pipeline_contracts import ClaimResolutionResult
    from brain_research.config import Settings
    from brain_research.domain.evaluation_submission import EvaluationPolicy
    from brain_research.domain.manager import ResearchAllocation
    from brain_research.domain.memory import ResearchMemory


if TYPE_CHECKING:
    from brain_research.domain.evaluation import EvaluationPolicy
    from brain_research.domain.memory import ResearchMemory
    from brain_research.domain.models_research import (
        ResearchHypothesis,
        ResearchPacket,
    )


from typing import TYPE_CHECKING as _TC

if _TC:
    from brain_research.llm_contracts.base import LLMClientProtocol


class _HypothesisStageBase:
    _: ResearchPacket
    active_target_cats: list[str]
    active_target_descs: list[str]
    active_target_kws: list[str]
    all_available_catalog_intents: list[str]
    allocation: ResearchAllocation | None
    allocation_categories: list[str]
    allocation_context: str
    allocation_contract: dict[str, Any]
    allocation_mismatch: bool
    allocation_objective: str
    anomaly_name: str
    batch_res: ResearchHypothesisBatch
    c_id: str
    c_text: str
    can_call_llm: bool
    card: CanonicalHypothesisCard
    catalog_backed_intents: list[str]
    claim_ids_set: set[str]
    claim_item: ResearchClaim
    claim_text: str
    claims_context: str
    claims_summary: str
    client: LLMClientProtocol | None
    contract_objective: str | None
    current: GraphStateModel
    current_categories: list[str]
    current_packet: ResearchPacket
    decision_str: str
    diag_feedback_lines: list[str]
    diag_feedback_str: str
    dossier: EvidenceDossier
    effective_mode: PipelineV2Mode
    evaluation_policy: EvaluationPolicy
    existing_f_ids: set[str]
    existing_hyp_texts: list[str]
    existing_hyps: list[ResearchHypothesis]
    existing_stmts: set[str]
    extra_claim_ids: list[str]
    extra_f: HypothesisFormulation
    extra_finding: ResearchFinding | dict[str, Any]
    extra_formulations: list[HypothesisFormulation]
    extra_h: ResearchHypothesis
    extra_hypotheses_to_enqueue: list[dict[str, Any]]
    grounded_hints: dict[str, list[str]]
    f_obj: ResearchFinding
    fail_str: str
    fallback_c: ResearchClaim
    fallback_claim: ResearchClaim
    fallback_claim_ids: list[str]
    fallback_intents: list[str]
    falsified_mechanisms: str
    fc_val: str
    findings_detail: str
    findings_sections: list[str]
    formulation: HypothesisFormulation | None
    goal: ResearchGoal
    h_id: str
    has_claim_match: bool
    historical_memory_context: str
    hyp_cats: list[str]
    hyp_descs: list[str]
    hyp_id: str
    hyp_kws: list[str]
    hyp_list_str: str
    hypothesis_context_hash: str | None
    hypothesis_lineage_id: str
    hypothesis_llm_metadata: dict[str, Any]
    is_fresh_hyp_allocation: bool
    is_pivot: bool
    llm_formulation_succeeded: bool
    mem: ResearchMemory
    mem_domain: ResearchMemory | None
    memory_payload: dict[str, Any]
    new_claim: ResearchClaim
    next_hyp_queued: ResearchHypothesis | None
    norm_extra: HypothesisFormulation
    output: GraphState
    packet: ResearchPacket
    packet_claim_ids: list[str]
    packet_contract_complete: bool
    parity: CardParityResult
    pending_candidate: AlphaCandidate
    pending_key: str
    pivot_catalog_intents: list[str]
    pivot_formulation: HypothesisFormulation | None
    pkt_hyp_clean: str
    policy_context: str
    positive_seeds: str
    prev_criteria_list: list[str]
    prev_criteria_str: str
    prev_hyp: ResearchHypothesis | None
    prev_mechanism: str
    prev_statement: str
    prior_hyp_context: str
    prompt_catalog_categories: list[str]
    prompt_target_reg: str
    prompt_target_univ: str
    queue_item: dict[str, Any]
    queue_packet_id: str | None
    raw_fallback_intents: list[str]
    reasons: str
    reconciled_form: HypothesisFormulation
    remaining_queue: list[dict[str, Any]]
    rendered_claims: list[str]
    rendered_neg: list[str]
    rendered_pos: list[str]
    res_mem: dict[str, Any]
    settings: Settings
    source_result: ClaimResolutionResult
    state: GraphState
    statement: str
    stmt: str
    synced_claim_text: str
    system_prompt: str
    target_cats: list[str]
    target_cats_source: list[str]
    target_descs: list[str]
    target_descs_source: list[str]
    target_kws: list[str]
    target_kws_source: list[str]
    target_reg: str
    target_univ: str
    topic_context_str: str
    txt: str
    updated_contract: dict[str, Any]
    user_prompt: str
    valid_catalog_categories: list[str]
    valid_claim_ids: set[str]

    def __init__(self, llm_client: Any | None = None) -> None:
        self.llm_client = llm_client
        self.sanitized_title: str
        self.sanitized_stmt: str
        self.raw_pivot: Any = None
        self.next_hyp: ResearchHypothesis | None = None
        self.hyp: ResearchHypothesis
        self.updated_packet: ResearchPacket
