"""Unit tests for Thematic Field Retrieval, Stopwords Expansion, and Adaptive Quota.

Tests Decision 49:
1. Stopwords expansion (COMMON_STOPWORDS with boilerplate/conjunctions/auxiliary verbs).
2. Thematic Taxonomy Mapping (THEME_CATEGORY_MAPPING for SHORT_INTEREST, SENTIMENT, ESG, etc.).
3. Thematic-Adaptive Quotas (Alternative vs Price/Volume vs Fundamental).
4. Strict enforcement of excluded_field_names (case-insensitive).
"""

from __future__ import annotations

from datetime import datetime, timezone

from brain_research.application.context_compiler import (
    COMMON_STOPWORDS,
    THEME_CATEGORY_MAPPING,
    retrieve_semantic_fields,
)
from brain_research.domain.alpha import (
    BrainCatalog,
    CatalogField,
    CatalogOperator,
    default_catalog,
)
from brain_research.domain.catalog_data import (
    THEME_CATEGORY_MAPPING as DOMAIN_THEME_CATEGORY_MAPPING,
)
from brain_research.domain.models import ResearchClaim, ResearchPacket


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


def test_theme_category_mapping_definitions() -> None:
    """Verify THEME_CATEGORY_MAPPING is defined in both domain and application modules with required specs."""
    assert THEME_CATEGORY_MAPPING is DOMAIN_THEME_CATEGORY_MAPPING

    expected_themes = {
        "SHORT_INTEREST": {
            "categories": ["OPTION", "PRICE_VOLUME"],
            "keywords": [
                "short_interest_ratio",
                "shares_sold_short",
                "put_call_ratio",
                "options_skew",
                "days_to_cover",
            ],
        },
        "SENTIMENT": {
            "categories": ["NEWS", "SOCIAL_MEDIA"],
        },
        "ESG_SUSTAINABILITY": {
            "categories": ["NEWS", "FUNDAMENTAL"],
        },
        "MARKET_MICROSTRUCTURE": {
            "categories": ["PRICE_VOLUME", "OPTION"],
        },
        "ANALYST_CONSENSUS": {
            "categories": ["ANALYST"],
        },
        "ANALYST_ESTIMATES": {
            "categories": ["ANALYST"],
        },
        "PRICE_VOLUME": {
            "categories": ["PRICE_VOLUME"],
        },
        "PRICE_MOMENTUM_REVERSAL": {
            "categories": ["PRICE_VOLUME"],
        },
        "FUNDAMENTAL_VALUATION": {
            "categories": ["FUNDAMENTAL"],
        },
        "FUNDAMENTAL_BASIC": {
            "categories": ["FUNDAMENTAL"],
        },
    }

    for theme, spec in expected_themes.items():
        assert theme in THEME_CATEGORY_MAPPING, (
            f"Theme {theme} missing from THEME_CATEGORY_MAPPING"
        )
        entry = THEME_CATEGORY_MAPPING[theme]
        for cat in spec["categories"]:
            assert cat in entry["categories"], f"Category {cat} missing in {theme}"
        if "keywords" in spec:
            for kw in spec["keywords"]:
                assert kw in entry.get("keywords", []), (
                    f"Keyword {kw} missing in {theme}"
                )


def test_thematic_mapping_and_adaptive_quota_alternative_short_interest() -> None:
    """Test Alternative / Short Interest theme (Remediation 3):

    - Maps to OPTION and PRICE_VOLUME categories.
    - Quota: Target Alternative >= 50%, Price/Volume >= 20%, Group >= 15% (capped at 2), Fundamental Anchor >= 15% (min 2).
    - Fundamental Anchor preserves >= 2 fundamental fields even in alternative themes.
    """
    fields = [
        # Target Alternative fields (OPTION category or short interest keywords)
        CatalogField(
            name="short_interest", category="OPTION", description="Short interest ratio"
        ),
        CatalogField(
            name="short_interest_ratio",
            category="OPTION",
            description="Short interest ratio",
        ),
        CatalogField(
            name="shares_sold_short",
            category="OPTION",
            description="Shares sold short count",
        ),
        CatalogField(
            name="put_call_ratio", category="OPTION", description="Put call ratio"
        ),
        CatalogField(
            name="options_skew", category="OPTION", description="Options skew"
        ),
        CatalogField(
            name="days_to_cover", category="OPTION", description="Days to cover"
        ),
        CatalogField(
            name="short_squeeze_risk",
            category="OPTION",
            description="Short squeeze risk indicator",
        ),
        CatalogField(
            name="news_sentiment",
            category="OPTION",
            description="Sentiment from news articles",
        ),
        CatalogField(
            name="news_volume", category="OPTION", description="News coverage volume"
        ),
        CatalogField(name="sent_buzz", category="OPTION", description="Buzz index"),
        CatalogField(
            name="media_count", category="OPTION", description="Media mentions count"
        ),
        CatalogField(
            name="social_sentiment",
            category="OPTION",
            description="Social sentiment score",
        ),
        CatalogField(
            name="analyst_rating",
            category="OPTION",
            description="Consensus analyst rating",
        ),
        # Price Volume fields
        CatalogField(
            name="close", category="PRICE_VOLUME", description="Closing price"
        ),
        CatalogField(name="open", category="PRICE_VOLUME", description="Opening price"),
        CatalogField(
            name="volume", category="PRICE_VOLUME", description="Trading volume"
        ),
        CatalogField(
            name="returns", category="PRICE_VOLUME", description="Daily stock return"
        ),
        CatalogField(
            name="adv20", category="PRICE_VOLUME", description="20d average volume"
        ),
        CatalogField(
            name="vwap",
            category="PRICE_VOLUME",
            description="Volume weighted average price",
        ),
        # Classification / Group fields
        CatalogField(
            name="subindustry",
            category="CLASSIFICATION",
            data_type="group",
            description="GICS Subindustry",
        ),
        CatalogField(
            name="sector",
            category="CLASSIFICATION",
            data_type="group",
            description="GICS Sector",
        ),
        CatalogField(
            name="industry",
            category="CLASSIFICATION",
            data_type="group",
            description="GICS Industry",
        ),
        # Irrelevant Fundamental fields
        CatalogField(
            name="fn_op_lease_min_pay_due_after_5y_a",
            category="FUNDAMENTAL",
            description="Operating lease min pay after 5y",
        ),
        CatalogField(
            name="fnd2_a_dbplannpicbnfcst",
            category="FUNDAMENTAL",
            description="Defined benefit plan pension cost",
        ),
        CatalogField(
            name="capex", category="FUNDAMENTAL", description="Capital expenditures"
        ),
        CatalogField(
            name="equity", category="FUNDAMENTAL", description="Debt to equity ratio"
        ),
        CatalogField(
            name="fnd_goodwill",
            category="FUNDAMENTAL",
            description="Goodwill impairment",
        ),
    ]
    catalog = BrainCatalog(
        catalog_version="test_thematic",
        fields=fields,
        operators=[CatalogOperator(name="ts_rank", min_args=2, max_args=2)],
    )

    packet = _make_packet(
        hypothesis="Stocks with sudden spikes in short interest ratio, put_call_ratio, options_skew, and days_to_cover experience negative drift",
        target_categories=["SHORT_INTEREST"],
        target_field_keywords=[
            "short_interest_ratio",
            "put_call_ratio",
            "options_skew",
            "days_to_cover",
            "short_squeeze_risk",
        ],
    )

    selected = retrieve_semantic_fields(catalog, packet, min_fields=10, max_fields=20)
    assert 10 <= len(selected) <= 20

    # Strict Quota Checks (Remediation 3):
    # Target Alternative should be >= 50%
    alt_fields = {
        "short_interest",
        "short_interest_ratio",
        "shares_sold_short",
        "put_call_ratio",
        "options_skew",
        "days_to_cover",
        "short_squeeze_risk",
        "news_sentiment",
        "news_volume",
        "sent_buzz",
        "media_count",
        "social_sentiment",
        "analyst_rating",
    }
    alt_count = sum(1 for f in selected if f in alt_fields)
    assert alt_count >= round(0.50 * len(selected)), (
        f"Target Alt count {alt_count} < 50% of {len(selected)}"
    )

    # Price / Volume should be >= 20%
    pv_fields = {"close", "open", "volume", "returns", "adv20", "vwap"}
    pv_count = sum(1 for f in selected if f in pv_fields)
    assert pv_count >= round(0.20 * len(selected)), (
        f"PV count {pv_count} < 20% of {len(selected)}"
    )

    # Group fields should be >= 15% and capped at 2
    group_fields = {"subindustry", "sector", "industry"}
    group_count = sum(1 for f in selected if f in group_fields)
    assert 1 <= group_count <= 2

    # Fundamental Anchor quota preserves >= 2 fundamental fields in all themes
    fund_fields = {
        "fn_op_lease_min_pay_due_after_5y_a",
        "fnd2_a_dbplannpicbnfcst",
        "capex",
        "equity",
        "fnd_goodwill",
    }
    fund_selected = [f for f in selected if f in fund_fields]
    assert len(fund_selected) >= 2, (
        f"Fundamental anchor quota failed: expected >= 2, got {len(fund_selected)}"
    )


def test_alternative_quota_does_not_leak_unrelated_categories() -> None:
    """Short-interest quota must not silently turn analyst/options/ESG fields into proxies."""
    fields = [
        CatalogField(
            name="short_interest", category="NEWS", description="Short interest ratio"
        ),
        CatalogField(
            name="short_interest_ratio",
            category="NEWS",
            description="Short interest ratio",
        ),
        CatalogField(
            name="news_sentiment", category="NEWS", description="News sentiment"
        ),
        CatalogField(
            name="analyst_rating",
            category="ANALYST",
            description="Consensus analyst rating",
        ),
        CatalogField(
            name="option_gamma",
            category="OPTIONS",
            description="Dealer option gamma exposure",
        ),
        CatalogField(
            name="esg_score",
            category="ESG",
            description="Environmental social governance score",
        ),
        CatalogField(
            name="close", category="PRICE_VOLUME", description="Closing price"
        ),
        CatalogField(
            name="volume", category="PRICE_VOLUME", description="Trading volume"
        ),
        CatalogField(
            name="sector",
            category="CLASSIFICATION",
            data_type="group",
            description="Sector",
        ),
        CatalogField(
            name="industry",
            category="CLASSIFICATION",
            data_type="group",
            description="Industry",
        ),
    ]
    catalog = BrainCatalog(
        catalog_version="short-interest-leakage-regression",
        fields=fields,
        operators=[CatalogOperator(name="rank", min_args=1, max_args=1)],
    )
    packet = _make_packet(
        hypothesis="Short interest pressure", target_categories=["SHORT_INTEREST"]
    )

    selected = retrieve_semantic_fields(catalog, packet, min_fields=1, max_fields=8)

    assert "short_interest" in selected
    assert not {"analyst_rating", "esg_score"}.intersection(selected)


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


def test_short_interest_fails_closed_without_mandatory_drivers() -> None:
    fields = [
        CatalogField(
            name="news_sentiment", category="NEWS", description="News sentiment"
        ),
        CatalogField(
            name="close", category="PRICE_VOLUME", description="Closing price"
        ),
        CatalogField(
            name="volume", category="PRICE_VOLUME", description="Trading volume"
        ),
    ]
    catalog = BrainCatalog(
        catalog_version="mandatory-driver-test",
        fields=fields,
        operators=[CatalogOperator(name="ts_rank", min_args=2, max_args=2)],
    )
    packet = _make_packet(
        hypothesis="Short interest pressure", target_categories=["SHORT_INTEREST"]
    )
    selected = retrieve_semantic_fields(catalog, packet, min_fields=1, max_fields=3)
    assert selected.telemetry["catalog_supported"] is False
    assert selected.telemetry["is_supported"] is False
    assert selected.telemetry["mandatory_status"]["SHORT_INTEREST"] is False
    assert selected.telemetry["rejected_alternatives"]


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


def test_compute_semantic_compatibility_with_theme_mapping() -> None:
    """Verify compute_semantic_compatibility properly recognizes mapped categories for abstract themes."""
    from brain_research.application.context_compiler import (
        compute_semantic_compatibility,
    )

    fields = [
        CatalogField(
            name="short_interest", category="NEWS", description="Short interest ratio"
        ),
        CatalogField(
            name="days_to_cover", category="NEWS", description="Days to cover"
        ),
        CatalogField(
            name="close", category="PRICE_VOLUME", description="Closing price"
        ),
    ]
    catalog = BrainCatalog(
        catalog_version="compat_test",
        fields=fields,
        operators=[CatalogOperator(name="ts_rank", min_args=2, max_args=2)],
    )

    result = compute_semantic_compatibility(
        target_keywords=["short_interest", "days_to_cover"],
        target_categories=["SHORT_INTEREST"],
        selected_field_names=["short_interest", "days_to_cover", "close"],
        catalog=catalog,
    )

    assert result["is_supported"] is True
    assert result["compatibility_score"] >= 0.80
    assert "short_interest" in result["matched_proxies"]
    assert "days_to_cover" in result["matched_proxies"]
    assert not result["unmatched_proxies"]


# ============================================================================
# Remediation 3 Tests (Gói 3: Fundamental Anchor & Canonical Stem Priority)
# ============================================================================


def test_canonical_fundamental_fields_preserved_over_vendor_estimates() -> None:
    """AC-3: sales and cashflow_op are not eliminated by vendor estimate fields, swapping them if needed."""
    from brain_research.application.context_compiler import CANONICAL_FUNDAMENTAL_FIELDS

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
    from brain_research.application.context_compiler import CANONICAL_FUNDAMENTAL_FIELDS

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
    from brain_research.application.context_compiler import _expand_concept_tokens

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
