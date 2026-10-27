"""Context compiler base: _SemanticFieldRetrievalBase."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

from brain_research.domain.alpha_default_catalog import BrainCatalog
from brain_research.domain.models_research import ResearchPacket
from brain_research.domain.transformations import (
    parse_fast_expr as parse_fast_expr,
)

if TYPE_CHECKING:
    from brain_research.domain.models_research import (
        ResearchPacket,
    )

if TYPE_CHECKING:
    from collections.abc import Sequence

logger = logging.getLogger(__name__)


class _SemanticFieldRetrievalBase:
    _group_tier: dict[str, int]
    all_fund_fields: list[str]
    all_group_fields: list[str]
    all_names: set[str]
    all_price_fields: list[str]
    all_pv_fields: list[str]
    all_target_alt_fields: list[str]
    all_target_fields: list[str]
    alt_added: int
    alt_cats: set[str]
    alt_fields_by_cat: dict[str, list[str]]
    alt_keywords: list[str]
    attr: str
    available: set[str]
    best_kw_match: tuple[float, str] | None
    c_key: str
    candidate_fields: list[str]
    canonical_fund_fields: list[str]
    cat: str
    cat_key: str
    cat_keys: list[str]
    cat_name: str
    category_counts: dict[str, int]
    category_scores: list[float]
    ck: str
    concept_scores: list[float]
    conditioning_list: list[str]
    core_pv: set[str]
    cov: float
    cov_f: float | None
    cov_val: float | None
    data_type: str
    desc: str
    df: dict[str, int]
    doc: set[str]
    doc_str: str
    doc_tokens: set[str]
    documents: dict[str, set[str]]
    eff_cov: float
    effective_categories: set[str]
    effective_keywords: list[str]
    event_fields_excluded: list[str]
    excluded_set: set[str]
    explicit_target_keywords: list[str]
    f_cov: str | None
    f_delay: str | None
    f_desc: str
    f_desc_low: str
    f_ds: str
    f_ds_try: str
    f_low: str
    f_low_try: str
    f_name: str | None
    f_region: str | None
    f_sub_try: str
    f_subcat: str
    f_universe: str | None
    fallback_path: str
    field: str
    field_scores: dict[str, dict[str, Any]]
    field_tokens: set[str]
    field_type: str
    fields: list[str]
    freq: str
    fund_keywords: set[str]
    g: str
    group_target_min: int
    has_alternative: bool
    has_explicit_fundamental: bool
    has_meta: bool
    has_opt_risk: bool
    idf: float
    idx: int
    is_alt_category: bool
    is_basic_fund: bool
    is_canonical: bool
    is_daily: bool
    is_f_canonical: bool
    is_footnote_or_guidance: bool
    is_high_coverage_matrix: bool
    is_long_vendor: bool
    is_pure_liq_final: bool
    is_pure_liq_stage1: bool
    is_pure_pv: bool
    is_quarterly: bool
    item: object | None
    vector_hit: dict[str, Any]
    known_categories: dict[str, list[str]]
    kw_clean: str
    kw_score: float
    kw_snake: str
    kw_tokens: set[str]
    lexical_ranked: list[str]
    lexical_ranks: dict[str, int]
    lineage_id: str | None
    mapped_target_categories: set[str]
    matches: list[str]
    max_fund_target: int
    max_pv_target: int
    max_rounds: int
    meta: dict[str, Any] | None
    meta_f: str | None
    metadata: dict[str, Any]
    min_alt_target: int
    name_low: str
    name_low_s1: str
    name_lower: str
    names_value: Sequence[str]
    nature: str
    norm_cat: str
    opt_risk_fields: list[str]
    ordered_candidates: list[str]
    overlap: set[str]
    prev_field: str | None
    price_intent_tokens: set[str]
    price_target_min: int
    pv_keywords: list[str]
    q_alt: int
    q_fund: int
    q_group: int
    q_pv: int
    q_target: int
    q_target_alt: int
    q_text: str
    query: set[str]
    query_parts: list[str]
    ranked_candidates: list[str]
    raw_cat: str
    raw_category: str
    raw_names: Sequence[str]
    raw_requested_categories: list[str]
    req_intent_set: set[str]
    requires_price: bool
    result: list[str]
    role: str
    round_idx: int
    rrf: float
    s_field: str
    s_stem: str
    scale_anchors: list[str]
    score: float
    seen_stems: set[str]
    selected: list[str]
    selected_meta: dict[str, dict[str, Any] | None]
    semantic_ranked: list[str]
    semantic_ranks: dict[str, int]
    semantic_scores: dict[str, float]
    short_horizon: bool
    simple_stem_counts: dict[str, int]
    snapshot_hash: str | None
    st: str
    stem: str
    stem_counts: dict[str, int]
    stem_counts6: dict[str, int]
    stem_to_field: dict[str, str]
    target_count: int
    target_data_descs: list[str]
    target_horizon_days: int | None
    telemetry: dict[str, Any]
    toks: set[str]
    unknown_fields: set[str]
    use_vector_search: bool
    v_r: int
    v_rank_idx: int
    v_results: list[dict[str, Any]]
    val: str | None
    valid_candidates: list[str]
    values: str | None
    vector_bonus: float
    vector_ranks: dict[str, int]

    def __init__(
        self,
        catalog: BrainCatalog | Any,
        packet: ResearchPacket,
        topic: str | None,
        min_fields: int,
        max_fields: int,
        region: str | None,
        delay: int | None,
        universe: str | None,
        min_coverage: float | None,
        target_keywords: list[str] | None,
        target_categories: list[str] | None,
        excluded_field_names: list[str] | set[str] | None,
        required_intent_fields: list[str] | set[str] | None,
        expected_lineage_id: str | None,
        expected_context_snapshot_hash: str | None,
        regular_inputs_only: bool,
    ) -> None:
        self.catalog = catalog
        self.packet = packet
        self.topic = topic
        self.min_fields = min_fields
        self.max_fields = max_fields
        self.region = region
        self.delay = delay
        self.universe = universe
        self.min_coverage = min_coverage
        self.target_keywords = target_keywords
        self.target_categories = target_categories
        self.excluded_field_names = excluded_field_names
        self.required_intent_fields = required_intent_fields
        self.expected_lineage_id = expected_lineage_id
        self.expected_context_snapshot_hash = expected_context_snapshot_hash
        self.regular_inputs_only = regular_inputs_only
