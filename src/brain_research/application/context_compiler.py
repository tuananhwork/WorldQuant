"""Context Compiler for Alpha Generation.

Compiles research evidence, semantic fields, operator contracts, and decorrelation
directives into compact, structured prompts for the Alpha Generation LLM without
context pollution or dangling sections.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Sequence
from typing import Any

from brain_research.application.context_compiler_compression import (
    _CorrelationFeedbackCompressor,
    _ResearchEvidenceCompressor,
)
from brain_research.application.context_compiler_scoring import (
    _SemanticFieldRetrievalScoring,
)
from brain_research.application.context_compiler_support import _metric_stem
from brain_research.application.context_compiler_vector import (
    _VectorDescriptionRetrieval,
    is_short_horizon_context,
)
from brain_research.domain.alpha_default_catalog import BrainCatalog
from brain_research.domain.expression_limits import DENOMINATOR_GUARD_RULE
from brain_research.domain.fundamental_fields import CANONICAL_FUNDAMENTAL_FIELDS
from brain_research.domain.models_research import ResearchPacket
from brain_research.domain.transformations import (
    parse_fast_expr as parse_fast_expr,
)

logger = logging.getLogger(__name__)


def build_options_sparsity_safeguard_directive(
    has_options_risk: bool = False,
    options_fields: Sequence[str] | None = None,
) -> str:
    """Return a coverage observation when sparse Option fields are present."""
    if not has_options_risk and not options_fields:
        return ""
    field_str = f" ({', '.join(options_fields)})" if options_fields else ""
    return (
        "OPTIONS UNIVERSE COVERAGE & SPARSITY SAFEGUARD:\n"
        f"- Selected option fields{field_str} have sparse coverage among smaller-capitalization "
        "stocks in the universe; sparse coverage has produced LOW_SUB_UNIVERSE_SHARPE failures.\n"
        "- Account for coverage when combining or conditioning these fields, and select the "
        "handling method from the operators available in the catalog."
    )


def compress_research_evidence(packet: ResearchPacket) -> str:
    """Convert research evidence into concise structured insight:

    mechanism -> empirical claim -> alpha implication.
    Eliminates raw webpage crawl and citation homepage noise.
    Never hallucinates ungrounded research claims or defaults when evidence is absent.
    """
    return _ResearchEvidenceCompressor(packet=packet).run()


CORE_CANONICAL_FUNDAMENTAL_FIELDS: frozenset[str] = frozenset(
    {
        "sales",
        "revenue",
        "equity",
        "assets",
        "assets_curr",
        "liabilities",
        "liabilities_curr",
        "capex",
        "cash",
        "cash_st",
        "cashflow",
        "cashflow_op",
        "cash_flow_from_operations",
        "operating_income",
        "ebit",
        "ebitda",
        "net_income",
        "income",
        "pretax_income",
        "debt",
        "debt_st",
        "debt_lt",
        "interest_expense",
        "enterprise_value",
        "invested_capital",
        "working_capital",
        "retained_earnings",
        "receivable",
        "inventory",
        "ppent",
        "cogs",
        "gross_margin",
        "net_margin",
        "gross_profit",
        "roe",
        "roic",
        "return_assets",
        "return_equity",
        "current_ratio",
        "asset_turnover",
        "bookvalue_ps",
        "eps",
    }
)


def retrieve_fields_by_vector_descriptions(
    catalog: BrainCatalog | Any,
    packet: ResearchPacket,
    topic: str | None = None,
    *,
    region: str | None = None,
    delay: int | None = None,
    universe: str | None = None,
    min_coverage: float | None = None,
    excluded_field_names: list[str] | set[str] | None = None,
    expected_lineage_id: str | None = None,
    expected_context_snapshot_hash: str | None = None,
    regular_inputs_only: bool = True,
) -> list[str]:
    """Retrieve 4 to 6 elite fields matching hypothesis target_concepts.

    Pure Vector-Semantic Field Retrieval (VFR):
    1. Extracts target_concepts from the packet.
    2. Runs batch_search_field_descriptions against Qdrant vector store.
    3. Filters out excluded and event fields.
    4. Guarantees presence of 1 canonical grouping field (subindustry / industry / sector).
    5. Returns exactly 4 to 6 elite fields.
    """
    return _VectorDescriptionRetrieval(
        catalog=catalog,
        packet=packet,
        topic=topic,
        region=region,
        delay=delay,
        universe=universe,
        min_coverage=min_coverage,
        excluded_field_names=excluded_field_names,
        expected_lineage_id=expected_lineage_id,
        expected_context_snapshot_hash=expected_context_snapshot_hash,
        regular_inputs_only=regular_inputs_only,
    ).run()


class _SemanticFieldRetrieval(_SemanticFieldRetrievalScoring):
    """Method-object form of `retrieve_semantic_fields`: locals become attributes, phases become methods."""

    def run(self) -> list[str]:
        early = self._check_lineage_and_names()
        if early is not None:
            return early
        self._load_field_metadata()

        self._resolve_request_context()

        self.req_intent_set = {
            str(f).lower() for f in (self.required_intent_fields or [])
        }
        self.excluded_set = {
            str(f).lower() for f in (self.excluded_field_names or [])
        } - self.req_intent_set
        self.available: set[str] = set()
        self.event_fields_excluded: list[str] = []
        self._collect_available_fields()

        self.fallback_path = "none"
        # Never relax the metadata scope to satisfy a field-count preference. A
        # smaller prompt with valid region/delay/universe/license is safer than
        # silently handing the LLM incompatible fields.
        if len(self.available) < self.min_fields:
            self.fallback_path = "insufficient_scoped_fields"

        self._build_query_tokens()

        # Calculate token document frequency for BM25-like weighting
        self._build_document_index()

        # Deterministic semantic projection: expand controlled concept aliases and
        # compare them with field metadata. RRF combines this rank with the
        # lexical/BM25-like rank without adding a model/dependency to retrieval.
        self._compute_semantic_scores()

        self._rank_by_lexical_and_semantic()

        # Field categorization helpers for stratified quotas and unit safety

        # ADR-135: Canonical GICS Classification Hierarchy Priority
        # Subindustry (Tier 1) and Industry (Tier 2) are universally supported GICS groupings
        # in WorldQuant Brain for sub-universe risk evaluation. Prioritize them over vendor-specific
        # experimental clusters (Tier 10) to prevent degenerate partitions.
        self._partition_fields()

        self._seed_selection()

        # Target Keyword / Opportunity Proxy Coverage:
        # Ensure every explicit target keyword (e.g. beta, correlation, cashflow, roic) has its best
        # available clean catalog field included, preventing unmatched proxy starvation and synthetic approximations.
        self._apply_explicit_keywords()

        # Determine category characteristics for Category-Adaptive Quotas (Decision 49)
        self._classify_category_mode()

        # 3. Stratified Quotas (Category-Adaptive Quotas, Decision 49 & Remediation 3)
        self._apply_category_quotas()

        # 4. Fill remaining slots up to target_count with highest-scoring valid candidates
        # under strict Metric Stem Deduplication (max 1 variant per stem family)
        self._order_and_scale_anchors()

        # 5. Fallback only if distinct stems are fewer than min_fields.
        # Allow up to 2 fields per metric stem family and expose the path.
        self._fill_to_minimum()

        # Keep retrieval relevance order; downstream rendering may group by
        # category, but the list is also consumed as ranked context.
        self._apply_short_horizon_filter()
        return self._build_selection_result()

    def _load_field_metadata(self) -> None:
        """Collect field metadata and category index from the catalog."""
        self.fields = list(getattr(self.catalog, "fields", ()) or ())
        self.metadata: dict[str, Any] = {}
        self.known_categories: dict[str, list[str]] = {}

        for self.item in self.fields:
            name = str(getattr(self.item, "name", getattr(self.item, "field_name", "")))
            if name not in self.all_names:
                continue
            self.raw_category = str(getattr(self.item, "category", "") or "").strip()
            self.cat_key = (
                re.sub(r"[^a-z0-9]+", "_", self.raw_category.lower()).strip("_")
                or "unknown"
            )
            self.metadata[name] = self.item
            if self.cat_key != "unknown":
                self.known_categories.setdefault(self.cat_key, []).append(name)

        # Fields in all_names without catalog metadata are unknown
        self.unknown_fields = self.all_names - set(self.metadata.keys())
        for name in self.unknown_fields:
            self.metadata[name] = None

    def _resolve_request_context(self) -> None:
        """Resolve requested categories and the target horizon."""
        self.raw_requested_categories: list[str] = []
        if self.target_categories:
            self.raw_requested_categories.extend(
                [str(c) for c in self.target_categories if c]
            )
        if hasattr(self.packet, "target_categories") and self.packet.target_categories:
            self.raw_requested_categories.extend(
                [str(c) for c in self.packet.target_categories if c]
            )

        # Stage 1: Hard Metadata Scope Gate (Decision 36)
        self.target_horizon_days: int | None = None
        if hasattr(self.packet, "horizon") and self.packet.horizon:
            self.val = getattr(self.packet.horizon, "value", None)
            if isinstance(self.val, int):
                self.target_horizon_days = self.val
        if self.target_horizon_days is None:
            self.target_horizon_days = getattr(self.packet, "target_horizon_days", None)

        self.short_horizon = is_short_horizon_context(
            topic=self.topic,
            target_horizon_days=self.target_horizon_days,
            packet=self.packet,
        )

    def _compute_semantic_scores(self) -> None:
        """Compute semantic and vector rank scores for available fields."""
        self.semantic_scores: dict[str, float] = {}
        for name in self.available:
            self.meta = self.metadata[name]
            self.desc = (
                str(getattr(self.meta, "description", "") or "")
                if self.meta is not None
                else ""
            )
            self.cat = (
                str(getattr(self.meta, "category", "") or "")
                if self.meta is not None
                else ""
            )
            self.field_tokens = self.tokens(f"{name} {self.desc} {self.cat}")
            self.concept_scores = [
                len(self.tokens(keyword) & self.field_tokens)
                / max(1, len(self.tokens(keyword)))
                for keyword in (self.effective_keywords + self.target_data_descs)
                if self.tokens(keyword)
            ]
            self.category_scores = [
                len(self.tokens(category) & self.documents[name])
                / max(1, len(self.tokens(category)))
                for category in self.effective_categories
                if self.tokens(category)
            ]
            self.semantic_scores[name] = max(
                self.concept_scores + self.category_scores + [0.0]
            )

        self.vector_ranks: dict[str, int] = {}
        self.use_vector_search = True
        if self.use_vector_search:
            try:
                from brain_research.adapters.vector_store import (
                    search_vector_datafields,
                )

                self.q_text = " ".join([p for p in self.query_parts if p]).strip()
                if self.q_text:
                    self.v_results = search_vector_datafields(
                        self.q_text, top_k=min(100, len(self.available))
                    )
                    self.v_rank_idx = 1
                    for self.vector_hit in self.v_results:
                        self.f_name = self.vector_hit.get("name")
                        if (
                            self.f_name
                            and self.f_name in self.available
                            and self.f_name not in self.vector_ranks
                        ):
                            self.vector_ranks[self.f_name] = self.v_rank_idx
                            self.v_rank_idx += 1
            except Exception as exc:
                logger.warning(
                    "Vector store retrieval fallback to lexical/semantic scoring: %s",
                    exc,
                    exc_info=False,
                )

    def _rank_by_lexical_and_semantic(self) -> None:
        """Rank available fields by lexical and semantic score."""
        self.lexical_ranked = sorted(
            self.available, key=lambda n: (-self.lexical_score_field(n), n)
        )
        self.semantic_ranked = sorted(
            self.available, key=lambda n: (-self.semantic_scores[n], n)
        )
        self.lexical_ranks = {
            name: rank for rank, name in enumerate(self.lexical_ranked, start=1)
        }
        self.semantic_ranks = {
            name: rank for rank, name in enumerate(self.semantic_ranked, start=1)
        }

    def _partition_fields(self) -> None:
        """Partition available fields into group/price/fundamental/target buckets."""
        self._group_tier = {
            "subindustry": 1,
            "industry": 2,
            "sector": 3,
            "market": 4,
            "country": 5,
            "exchange": 6,
        }

        self.all_group_fields = sorted(
            [name for name in self.available if self.is_group(name)],
            key=lambda n: (
                self._group_tier.get(n.lower(), 10),
                -self.score_field(n),
                -len(self.query & self.tokens(n)),
                n,
            ),
        )

        self.all_price_fields = sorted(
            [name for name in self.available if self.is_price(name)],
            key=lambda n: (-self.score_field(n), n),
        )

        self.all_pv_fields = sorted(
            [name for name in self.available if self.is_price_volume(name)],
            key=lambda n: (not self.is_price(n), -self.score_field(n), n),
        )

        self.all_fund_fields = sorted(
            [name for name in self.available if self.is_fundamental(name)],
            key=lambda n: (
                0
                if n.lower() in CORE_CANONICAL_FUNDAMENTAL_FIELDS
                else (1 if n.lower() in CANONICAL_FUNDAMENTAL_FIELDS else 2),
                -self.score_field(n),
                n,
            ),
        )

        self.all_target_fields = sorted(
            [
                name
                for name in self.available
                if self.is_target_category(name) and not self.is_group(name)
            ],
            key=lambda n: (-self.score_field(n), n),
        )

        self.all_target_alt_fields = sorted(
            [name for name in self.available if self.is_target_alt(name)],
            key=lambda n: (-self.score_field(n), n),
        )

        # Rank non-group fields by semantic score
        self.candidate_fields = [n for n in self.available if not self.is_group(n)]
        self.ranked_candidates = sorted(
            self.candidate_fields,
            key=lambda n: (-self.score_field(n), n),
        )
        self.valid_candidates = [
            n for n in self.ranked_candidates if self.score_field(n) > -50.0
        ]

    def _seed_selection(self) -> None:
        """Seed the selection with group and price anchors."""
        self.target_count = max(self.min_fields, min(self.max_fields, 64))
        self.selected: list[str] = []
        self.seen_stems: set[str] = set()
        self.stem_to_field: dict[str, str] = {}
        self.simple_stem_counts: dict[str, int] = {}

        # Essential Group Gate: always preserve at least 1-2 Group fields to avoid AST Unit Gate mismatch
        self.group_target_min = min(2, len(self.all_group_fields))
        for self.g in self.all_group_fields:
            if (
                sum(1 for f in self.selected if self.is_group(f))
                >= self.group_target_min
            ):
                break
            self.try_add(self.g)

        # Price fields are mandatory only for explicit price, volume, or flow hypotheses.
        self.price_intent_tokens = {
            "price",
            "volume",
            "flow",
            "return",
            "momentum",
            "liquidity",
            "turnover",
            "volatility",
        }
        self.requires_price = bool(self.query & self.price_intent_tokens) or any(
            any(token in category.lower() for token in self.price_intent_tokens)
            for category in self.raw_requested_categories
        )
        self.price_target_min = (
            min(2, len(self.all_price_fields))
            if self.requires_price
            else min(1, len(self.all_price_fields))
        )
        for p in self.all_price_fields:
            if (
                sum(1 for f in self.selected if self.is_price(f))
                >= self.price_target_min
            ):
                break
            self.try_add(p)

    def _order_and_scale_anchors(self) -> None:
        """Fill remaining slots in policy order and add scale anchors."""
        if self.is_pure_pv:
            self.ordered_candidates = (
                [
                    f
                    for f in self.valid_candidates
                    if self.is_price_volume(f) and f not in self.selected
                ]
                + [
                    f
                    for f in self.valid_candidates
                    if not self.is_price_volume(f)
                    and not self.is_fundamental(f)
                    and f not in self.selected
                ]
                + [
                    f
                    for f in self.valid_candidates
                    if self.is_fundamental(f) and f not in self.selected
                ]
            )
        elif self.is_alt_category:
            self.ordered_candidates = (
                [
                    f
                    for f in self.valid_candidates
                    if self.is_target_alt(f) and f not in self.selected
                ]
                + [
                    f
                    for f in self.valid_candidates
                    if self.is_price_volume(f) and f not in self.selected
                ]
                + [
                    f
                    for f in self.valid_candidates
                    if self.is_group(f) and f not in self.selected
                ]
                + [
                    f
                    for f in self.valid_candidates
                    if self.is_fundamental(f) and f not in self.selected
                ]
            )
        else:
            self.ordered_candidates = [
                f for f in self.valid_candidates if f not in self.selected
            ]

        for f in self.ordered_candidates:
            if len(self.selected) >= self.target_count:
                break
            self.try_add(f)

        # Baseline Scale & Normalization Anchors (Decision 75):
        # Ensure baseline scaling fields (cap, adv20, returns, volume, close, equity) are available for ratio denominators
        self.scale_anchors = (
            ["adv20", "volume", "close", "vwap", "cap"]
            if self.short_horizon
            else ["cap", "adv20", "returns", "volume", "close", "equity", "sales"]
        )
        for self.s_field in self.scale_anchors:
            if len(self.selected) >= self.target_count:
                break
            if (
                self.s_field in self.available
                and self.s_field not in self.selected
                and self.s_field.lower() not in self.excluded_set
            ):
                if sum(1 for s in self.selected if s.lower() in self.scale_anchors) < 2:
                    self.try_add(self.s_field)

    def _fill_to_minimum(self) -> None:
        """Backfill the selection up to the minimum field count."""
        if len(self.selected) < self.min_fields:
            if self.fallback_path == "none":
                self.fallback_path = "stem_dedup_relaxed"
            self.stem_counts: dict[str, int] = {}
            for s in self.selected:
                self.stem = _metric_stem(s)
                self.stem_counts[self.stem] = self.stem_counts.get(self.stem, 0) + 1
            for f in self.ordered_candidates:
                if len(self.selected) >= self.min_fields:
                    break
                if f in self.selected or f.lower() in self.excluded_set:
                    continue
                self.stem = _metric_stem(f)
                if self.stem_counts.get(self.stem, 0) < 2:
                    self.stem_counts[self.stem] = self.stem_counts.get(self.stem, 0) + 1
                    self.selected.append(f)

        # 6. Absolute safety fallback to reach min_fields if candidate pool allows
        if len(self.selected) < self.min_fields and self.available:
            if self.fallback_path == "none":
                self.fallback_path = "ranked_candidate_fill"
            self.stem_counts6: dict[str, int] = {}
            for s in self.selected:
                self.st = _metric_stem(s)
                self.stem_counts6[self.st] = self.stem_counts6.get(self.st, 0) + 1
            for f in self.ranked_candidates:
                if f not in self.selected and f.lower() not in self.excluded_set:
                    self.st = _metric_stem(f)
                    if self.stem_counts6.get(self.st, 0) < 3:
                        self.stem_counts6[self.st] = (
                            self.stem_counts6.get(self.st, 0) + 1
                        )
                        self.selected.append(f)
                if len(self.selected) >= self.min_fields:
                    break
            if len(self.selected) < self.min_fields:
                for f in self.ranked_candidates:
                    if f not in self.selected and f.lower() not in self.excluded_set:
                        self.selected.append(f)
                    if len(self.selected) >= self.min_fields:
                        break


def retrieve_semantic_fields(
    catalog: BrainCatalog | Any,
    packet: ResearchPacket,
    topic: str | None = None,
    *,
    min_fields: int = 10,
    max_fields: int = 25,
    region: str | None = None,
    delay: int | None = None,
    universe: str | None = None,
    min_coverage: float | None = None,
    target_keywords: list[str] | None = None,
    target_categories: list[str] | None = None,
    excluded_field_names: list[str] | set[str] | None = None,
    required_intent_fields: list[str] | set[str] | None = None,
    expected_lineage_id: str | None = None,
    expected_context_snapshot_hash: str | None = None,
    regular_inputs_only: bool = False,
) -> list[str]:
    """Retrieve Top-K (10-25) relevant fields using hierarchical filtering and hybrid semantic scoring.

    Stage 1: Hard Metadata Scope Gate (filters region, delay, universe, coverage, license).
    Stage 2: Thematic / Category Routing (target_categories and target_keywords weighting).
    Stage 3: Hybrid BM25 & Semantic Scoring with Stem Deduplication and Group preservation.
    """
    return _SemanticFieldRetrieval(
        catalog=catalog,
        packet=packet,
        topic=topic,
        min_fields=min_fields,
        max_fields=max_fields,
        region=region,
        delay=delay,
        universe=universe,
        min_coverage=min_coverage,
        target_keywords=target_keywords,
        target_categories=target_categories,
        excluded_field_names=excluded_field_names,
        required_intent_fields=required_intent_fields,
        expected_lineage_id=expected_lineage_id,
        expected_context_snapshot_hash=expected_context_snapshot_hash,
        regular_inputs_only=regular_inputs_only,
    ).run()


def compress_correlation_feedback(
    known_correlations: list[dict[str, Any]] | list[Any] | Any | None,
    catalog: Any | None = None,
) -> str:
    """Format known self-correlated alphas into structural fingerprints and negative factor patterns.

    Sanitizes phantom fields when catalog is provided and protects primitive operators from negative bans.
    Guarantees no dangling empty section headers.
    """
    return _CorrelationFeedbackCompressor(
        known_correlations=known_correlations, catalog=catalog
    ).run()


def build_abstract_operator_grammar_and_intuition() -> str:
    """Return abstract FASTEXPR grammar guidance without sample formulas or archetypes."""
    return (
        "FASTEXPR GRAMMAR GUIDANCE:\n"
        "- Signals are built from time-series transformations, cross-sectional normalization and "
        "interactions; choose whichever the hypothesis mechanism implies.\n"
        "- Temporal smoothing and group neutralization are tools for meeting the policy turnover "
        "and concentration thresholds, not mandatory wrappers.\n"
        "- Ratios must use denominators with a scale comparable to the numerator; "
        f"{DENOMINATOR_GUARD_RULE}."
    )


def build_dynamic_exploration_guidance(
    catalog: BrainCatalog | Any,
    injected_fields: list[str],
) -> str:
    """Generate dynamic exploration guidance strictly derived from the actually injected fields and catalog.

    Does not hardcode News Sentiment, Options, or Short Interest if absent.
    """
    fields_list = getattr(catalog, "fields", [])
    by_name = (
        {getattr(f, "name", str(f)): f for f in fields_list} if fields_list else {}
    )

    categories_in_context: set[str] = set()
    # Guidance remains structure-agnostic; categories only describe available context.
    for fname in injected_fields:
        f = by_name.get(fname)
        if f:
            raw_cat = re.sub(
                r"[^A-Z0-9]+", "_", str(getattr(f, "category", "") or "").upper()
            ).strip("_")
            if raw_cat and raw_cat not in {"UNKNOWN", "OTHER", "CLASSIFICATION"}:
                categories_in_context.add(raw_cat)

    core_cats = {"FUNDAMENTAL", "FUNDAMENTAL_BASIC", "PRICE_VOLUME"}
    alt_in_context = (
        categories_in_context - core_cats - {"UNKNOWN", "OTHER", "CLASSIFICATION"}
    )

    has_fundamental = "FUNDAMENTAL" in categories_in_context
    has_fundamental_basic = "FUNDAMENTAL_BASIC" in categories_in_context
    has_pv = "PRICE_VOLUME" in categories_in_context

    if (has_fundamental or has_fundamental_basic) and has_pv:
        if has_fundamental_basic and not has_fundamental:
            core_desc = "FUNDAMENTAL_BASIC or PRICE_VOLUME"
        else:
            core_desc = "FUNDAMENTAL or PRICE_VOLUME"
    elif has_fundamental:
        core_desc = "FUNDAMENTAL"
    elif has_fundamental_basic:
        core_desc = "FUNDAMENTAL_BASIC"
    elif has_pv:
        core_desc = "PRICE_VOLUME"
    else:
        core_desc = "PRICE_VOLUME"

    # Dynamic: Open exploration guidance derived from catalog metadata without mandatory constraints
    if not alt_in_context:
        return (
            f"CROSS-DATASET & EXPLORATION GUIDANCE: Formulate diverse signals across the batch within "
            f"{core_desc} using the allowed field catalog."
        )

    listed_alts = ", ".join(sorted(alt_in_context))
    return (
        f"CROSS-DATASET & EXPLORATION GUIDANCE: Candidates may be built within a single domain "
        f"({core_desc}) or across the categories present in the injected fields "
        f"({listed_alts}), whichever the hypothesis mechanism supports."
    )


def bound_excluded_expressions(
    excluded_expressions: Sequence[str] | None,
    limit: int = 50,
    hypothesis_id: str | None = None,
    experiments: Sequence[Any] | None = None,
) -> list[str]:
    """Limit excluded expressions in LLM prompt context to at most `limit` (default 50).

    Prioritizes recent expressions matching the active hypothesis scope when experiments are available.
    """
    if not excluded_expressions:
        return []

    clean = [str(e).strip() for e in excluded_expressions if e and str(e).strip()]
    if not clean:
        return []

    if hypothesis_id and experiments:
        hyp_exprs: set[str] = set()
        for exp in experiments:
            exp_hyp = getattr(exp, "hypothesis_id", None) or (
                getattr(exp.candidate, "hypothesis_id", None)
                if hasattr(exp, "candidate") and exp.candidate
                else None
            )
            if exp_hyp == hypothesis_id:
                expr = getattr(exp, "expression", None) or (
                    getattr(exp.candidate, "expression", None)
                    if hasattr(exp, "candidate") and exp.candidate
                    else None
                )
                if expr:
                    hyp_exprs.add(str(expr).strip())

        matching = [e for e in clean if e in hyp_exprs]
        if matching:
            if len(matching) >= limit:
                return matching[-limit:]
            remaining = [e for e in clean if e not in hyp_exprs]
            needed = limit - len(matching)
            return remaining[-needed:] + matching if needed > 0 else matching

    return clean[-limit:]
