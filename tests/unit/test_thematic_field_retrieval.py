"""Unit tests for Thematic Field Retrieval, Stopwords Expansion, and Adaptive Quota.

Tests Decision 49:
1. Stopwords expansion (COMMON_STOPWORDS with boilerplate/conjunctions/auxiliary verbs).
2. Thematic Taxonomy Mapping (THEME_CATEGORY_MAPPING for SHORT_INTEREST, SENTIMENT, ESG, etc.).
3. Thematic-Adaptive Quotas (Alternative vs Price/Volume vs Fundamental).
4. Strict enforcement of excluded_field_names (case-insensitive).
"""

from __future__ import annotations

from datetime import datetime, timezone

from brain_research.application.context_compiler import retrieve_semantic_fields
from brain_research.application.context_compiler_support import COMMON_STOPWORDS
from brain_research.domain.alpha import default_catalog
from brain_research.domain.alpha_default_catalog import (
    BrainCatalog,
    CatalogField,
    CatalogOperator,
)
from brain_research.domain.models_research import ResearchClaim, ResearchPacket


def _make_packet(
    hypothesis: str = "Short interest momentum and utilization dynamics",
    target_categories: list[str] | None = None,
    target_field_keywords: list[str] | None = None,
) -> ResearchPacket:
    claim = ResearchClaim(
        claim_id="claim-thematic-1",
        text=f"Empirical evidence supporting {hypothesis}",
        source_ids=["src-1"],
        as_of=datetime.now(timezone.utc),
        leakage_checked=True,
    )
    return ResearchPacket(
        packet_id="pkt-thematic-test",
        source_manifest=["test_src"],
        claims=[claim],
        hypothesis=hypothesis,
        target_categories=target_categories or [],
        target_field_keywords=target_field_keywords or [],
        created_at=datetime.now(timezone.utc),
    )


def test_expanded_common_stopwords() -> None:
    """Verify COMMON_STOPWORDS contains all required conjunctions, auxiliary verbs, and metadata tokens."""
    required_stopwords = {
        "a",
        "an",
        "and",
        "as",
        "at",
        "by",
        "for",
        "from",
        "in",
        "is",
        "of",
        "on",
        "that",
        "the",
        "to",
        "with",
        "or",
        "when",
        "where",
        "which",
        "who",
        "whom",
        "whose",
        "why",
        "how",
        "what",
        "can",
        "could",
        "would",
        "should",
        "will",
        "must",
        "not",
        "non",
        "term",
        "prior",
        "daily",
        "date",
        "symbol",
        "total",
        "number",
        "amount",
        "value",
        "change",
        "pct",
        "ratio",
        "than",
        "then",
        "these",
        "those",
        "this",
        "each",
        "all",
        "has",
        "have",
        "had",
        "been",
        "are",
        "were",
        "was",
        "be",
        "being",
        "but",
        "into",
        "about",
        "above",
        "across",
        "after",
        "before",
        "between",
        "both",
        "during",
        "either",
        "neither",
        "only",
        "other",
        "same",
        "some",
        "such",
        "through",
        "under",
        "until",
        "while",
        "you",
        "your",
    }
    missing = required_stopwords - COMMON_STOPWORDS
    assert not missing, f"Missing required stopwords: {missing}"


def test_thematic_adaptive_quota_pure_price_volume() -> None:
    """Test Purely Price/Volume theme:

    - Quota: Price/Volume >= 60%, Group >= 20% (capped at 2), Alternative/Other <= 20%.
    - Fundamental fields are NOT forced.
    """
    fields = [
        # PV fields (plenty)
        CatalogField(name="close", category="PRICE_VOLUME"),
        CatalogField(name="open", category="PRICE_VOLUME"),
        CatalogField(name="high", category="PRICE_VOLUME"),
        CatalogField(name="low", category="PRICE_VOLUME"),
        CatalogField(name="volume", category="PRICE_VOLUME"),
        CatalogField(name="returns", category="PRICE_VOLUME"),
        CatalogField(name="vwap", category="PRICE_VOLUME"),
        CatalogField(name="adv20", category="PRICE_VOLUME"),
        CatalogField(name="adv60", category="PRICE_VOLUME"),
        CatalogField(name="turnover", category="PRICE_VOLUME"),
        CatalogField(name="cap", category="PRICE_VOLUME"),
        CatalogField(name="sharesout", category="PRICE_VOLUME"),
        CatalogField(name="split", category="PRICE_VOLUME"),
        # Groups
        CatalogField(name="subindustry", category="CLASSIFICATION", data_type="group"),
        CatalogField(name="sector", category="CLASSIFICATION", data_type="group"),
        CatalogField(name="industry", category="CLASSIFICATION", data_type="group"),
        # Other / Fundamental
        CatalogField(name="sales", category="FUNDAMENTAL"),
        CatalogField(name="assets", category="FUNDAMENTAL"),
        CatalogField(name="ebitda", category="FUNDAMENTAL"),
        CatalogField(name="sentiment_score", category="NEWS"),
    ]
    catalog = BrainCatalog(
        catalog_version="pv_test",
        fields=fields,
        operators=[CatalogOperator(name="ts_rank", min_args=2, max_args=2)],
    )

    packet = _make_packet(
        hypothesis="High intraday volume volatility predicts price momentum continuation",
        target_categories=["PRICE_MOMENTUM_REVERSAL"],
    )

    selected = retrieve_semantic_fields(catalog, packet, min_fields=10, max_fields=20)
    pv_names = {
        "close",
        "open",
        "high",
        "low",
        "volume",
        "returns",
        "vwap",
        "adv20",
        "adv60",
        "turnover",
        "cap",
        "sharesout",
        "split",
    }
    pv_count = sum(1 for f in selected if f in pv_names)
    assert pv_count >= round(0.60 * len(selected)), (
        f"PV count {pv_count} < 60% of {len(selected)}"
    )

    group_count = sum(1 for f in selected if f in {"subindustry", "sector", "industry"})
    assert 1 <= group_count <= 2


def test_thematic_adaptive_quota_fundamental_dominated() -> None:
    """Test Fundamental dominated theme:

    - Quota: Fundamental ~40%, Price/Volume ~20%, Group ~15%, Target ~25%.
    """
    fields = [
        # Fundamental fields
        CatalogField(name="sales", category="FUNDAMENTAL"),
        CatalogField(name="equity", category="FUNDAMENTAL"),
        CatalogField(name="assets", category="FUNDAMENTAL"),
        CatalogField(name="liabilities", category="FUNDAMENTAL"),
        CatalogField(name="debt", category="FUNDAMENTAL"),
        CatalogField(name="ebitda", category="FUNDAMENTAL"),
        CatalogField(name="operating_income", category="FUNDAMENTAL"),
        CatalogField(name="cashflow_op", category="FUNDAMENTAL"),
        CatalogField(name="capex", category="FUNDAMENTAL"),
        CatalogField(name="retained_earnings", category="FUNDAMENTAL"),
        # PV fields
        CatalogField(name="close", category="PRICE_VOLUME"),
        CatalogField(name="open", category="PRICE_VOLUME"),
        CatalogField(name="volume", category="PRICE_VOLUME"),
        CatalogField(name="returns", category="PRICE_VOLUME"),
        CatalogField(name="vwap", category="PRICE_VOLUME"),
        # Groups
        CatalogField(name="subindustry", category="CLASSIFICATION", data_type="group"),
        CatalogField(name="sector", category="CLASSIFICATION", data_type="group"),
        # News
        CatalogField(name="news_count", category="NEWS"),
    ]
    catalog = BrainCatalog(
        catalog_version="fund_test",
        fields=fields,
        operators=[CatalogOperator(name="ts_rank", min_args=2, max_args=2)],
    )

    packet = _make_packet(
        hypothesis="Operating cash flow relative to enterprise value valuation spread",
        target_categories=["FUNDAMENTAL_VALUATION"],
    )

    selected = retrieve_semantic_fields(catalog, packet, min_fields=10, max_fields=20)
    fund_names = {
        "sales",
        "equity",
        "assets",
        "liabilities",
        "debt",
        "ebitda",
        "operating_income",
        "cashflow_op",
        "capex",
        "retained_earnings",
    }
    fund_count = sum(1 for f in selected if f in fund_names)
    assert fund_count >= round(0.35 * len(selected)), (
        f"Fundamental count {fund_count} < 35% of {len(selected)}"
    )


def test_excluded_field_names_strictly_respected_case_insensitively() -> None:
    """Verify excluded_field_names is strictly respected in Stage 1 and Stage 3 regardless of casing."""
    cat = default_catalog()
    packet = _make_packet(
        hypothesis="Short interest with borrow fee and closing price momentum",
        target_categories=["SHORT_INTEREST"],
    )

    # Exclude both lowercase and UPPERCASE field names
    excluded = ["close", "SHORT_INTEREST", "SUBINDUSTRY", "borrow_fee"]
    selected = retrieve_semantic_fields(
        cat,
        packet,
        min_fields=10,
        max_fields=20,
        excluded_field_names=excluded,
    )

    selected_lower = {f.lower() for f in selected}
    for ex in excluded:
        assert ex.lower() not in selected_lower, (
            f"Excluded field '{ex}' was unexpectedly selected: {selected}"
        )


def test_selection_emits_field_scores_and_quota_counters() -> None:
    fields = [
        CatalogField(
            name="short_interest", category="NEWS", description="Short interest ratio"
        ),
        CatalogField(
            name="days_to_cover",
            category="NEWS",
            description="Days to cover short interest",
        ),
        CatalogField(
            name="borrow_utilization", category="NEWS", description="Borrow utilization"
        ),
        CatalogField(
            name="short_volume",
            category="PRICE_VOLUME",
            description="Short sale volume concentration",
        ),
    ]
    catalog = BrainCatalog(
        catalog_version="telemetry-test",
        fields=fields,
        operators=[CatalogOperator(name="ts_rank", min_args=2, max_args=2)],
    )
    packet = _make_packet(
        hypothesis="Short interest pressure", target_categories=["SHORT_INTEREST"]
    )
    selected = retrieve_semantic_fields(catalog, packet, min_fields=1, max_fields=4)
    assert set(selected.telemetry["field_scores"]) == set(selected)
    assert all(
        "matched_proxy" in item and "mandatory" in item
        for item in selected.telemetry["field_scores"].values()
    )
    assert "quota_counters" in selected.telemetry


# ============================================================================
# Remediation 3 Tests (Gói 3: Fundamental Anchor & Canonical Stem Priority)
# ============================================================================


def test_canonical_fundamental_fields_preserved_over_vendor_estimates() -> None:
    """AC-3: sales and cashflow_op are not eliminated by vendor estimate fields, swapping them if needed."""
    from brain_research.application.context_compiler_support import (
        CANONICAL_FUNDAMENTAL_FIELDS,
    )

    assert "sales" in CANONICAL_FUNDAMENTAL_FIELDS
    assert "cashflow_op" in CANONICAL_FUNDAMENTAL_FIELDS

    fields = [
        CatalogField(name="subindustry", category="CLASSIFICATION", data_type="group"),
        CatalogField(name="close", category="PRICE_VOLUME"),
        CatalogField(name="volume", category="PRICE_VOLUME"),
        # Vendor estimate fields with identical stems
        CatalogField(
            name="anl4_fs_detail_estimates_sales_low",
            category="ANALYST",
            description="Analyst low sales estimate consensus",
        ),
        CatalogField(
            name="anl4_cashflow_op_high",
            category="ANALYST",
            description="Analyst operating cash flow high estimate",
        ),
        # Clean canonical fields
        CatalogField(name="sales", category="FUNDAMENTAL", description="Sales revenue"),
        CatalogField(
            name="cashflow_op",
            category="FUNDAMENTAL",
            description="Operating cash flow",
        ),
        CatalogField(
            name="equity", category="FUNDAMENTAL", description="Common equity"
        ),
    ]
    catalog = BrainCatalog(
        catalog_version="test_swap_canonical",
        fields=fields,
        operators=[CatalogOperator(name="ts_rank", min_args=2, max_args=2)],
    )
    packet = _make_packet(
        hypothesis="Sales and cash flow accruals relative to analyst forecasts",
        target_categories=["ANALYST_ESTIMATES"],
    )

    selected = retrieve_semantic_fields(catalog, packet, min_fields=4, max_fields=10)

    # Canonical fields must be retained
    assert "sales" in selected, (
        "Canonical 'sales' was omitted in presence of vendor estimate"
    )
    assert "cashflow_op" in selected, (
        "Canonical 'cashflow_op' was omitted in presence of vendor estimate"
    )
    # Vendor fields sharing the same metric stem must NOT cannibalize canonical fields
    assert "anl4_fs_detail_estimates_sales_low" not in selected, (
        "Vendor sales duplicate should have been swapped out"
    )
    assert "anl4_cashflow_op_high" not in selected, (
        "Vendor cashflow duplicate should have been swapped out"
    )


def test_fundamental_quota_always_at_least_two_across_all_themes() -> None:
    """AC-3: In all themes (Alternative, PV, Fundamental, General), Fundamental quota is >= 2 fields."""
    from brain_research.application.context_compiler_support import (
        CANONICAL_FUNDAMENTAL_FIELDS,
    )

    cat = default_catalog()
    canonical_fund = set(CANONICAL_FUNDAMENTAL_FIELDS)

    themes_to_test = [
        ("SHORT_INTEREST", "Short interest spike and utilization dynamics"),
        ("SENTIMENT", "News sentiment and social buzz impact on returns"),
        ("ANALYST_ESTIMATES", "Analyst earnings revisions and consensus target price"),
        (
            "MARKET_MICROSTRUCTURE",
            "Order flow toxicity and options implied volatility skew",
        ),
        ("PRICE_MOMENTUM_REVERSAL", "Short-term mean reversion and volume momentum"),
        (
            "FUNDAMENTAL_VALUATION",
            "Operating cashflow to enterprise value valuation spread",
        ),
    ]

    for theme, hypothesis in themes_to_test:
        packet = _make_packet(
            hypothesis=hypothesis,
            target_categories=[theme],
        )
        selected = retrieve_semantic_fields(cat, packet, min_fields=10, max_fields=20)
        fund_count = sum(1 for f in selected if f in canonical_fund)
        assert fund_count >= 2, (
            f"Theme '{theme}' failed to reserve Fundamental Anchor quota (got {fund_count} < 2 in {selected})"
        )


def test_financial_phrase_tokenization_cashflow_operating_income() -> None:
    """Verify tokenizer splits compound financial concepts for matching."""
    from brain_research.application.context_compiler_support import (
        _expand_concept_tokens,
    )

    # cashflow tokenization
    cf_tokens = _expand_concept_tokens("cashflow")
    assert {"cashflow", "cash", "flow"}.issubset(cf_tokens)

    # cash flow tokenization
    cf_space_tokens = _expand_concept_tokens("cash flow from operations")
    assert {"cashflow", "cash", "flow"}.issubset(cf_space_tokens)

    # operating income tokenization
    oi_tokens = _expand_concept_tokens("operating_income")
    assert {"operating_income", "operating", "income"}.issubset(oi_tokens)


def test_lexical_score_penalizes_long_vendor_and_rewards_canonical() -> None:
    """Verify BM25 penalty for footnote/guidance/long vendor and bonus for canonical fields."""
    fields = [
        CatalogField(
            name="sales",
            category="FUNDAMENTAL",
            description="Sales revenue",
            coverage=1.0,
        ),
        CatalogField(
            name="anl4_fs_detail_estimates_sales_low",
            category="ANALYST",
            description="Guidance footnote estimate",
            coverage=0.7,
        ),
        CatalogField(name="subindustry", category="CLASSIFICATION", data_type="group"),
        CatalogField(name="close", category="PRICE_VOLUME"),
    ]
    catalog = BrainCatalog(
        catalog_version="test_lexical",
        fields=fields,
        operators=[CatalogOperator(name="ts_rank", min_args=2, max_args=2)],
    )
    packet = _make_packet(
        hypothesis="Sales analysis", target_categories=["FUNDAMENTAL"]
    )

    res = retrieve_semantic_fields(catalog, packet, min_fields=2, max_fields=10)
    field_scores = res.telemetry.get("field_scores", {})

    sales_score = field_scores.get("sales", {}).get("score", 0.0)
    vendor_score = field_scores.get("anl4_fs_detail_estimates_sales_low", {}).get(
        "score", 0.0
    )

    # Canonical sales should strongly outscore the long vendor estimate field
    assert sales_score > vendor_score, (
        f"Sales score {sales_score} <= Vendor score {vendor_score}"
    )
