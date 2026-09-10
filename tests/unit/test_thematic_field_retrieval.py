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
        "a", "an", "and", "as", "at", "by", "for", "from", "in", "is", "of", "on", "that", "the", "to", "with",
        "or", "when", "where", "which", "who", "whom", "whose", "why", "how", "what", "can", "could", "would",
        "should", "will", "must", "not", "non", "term", "prior", "daily", "date", "symbol", "total", "number",
        "amount", "value", "change", "pct", "ratio", "than", "then", "these", "those", "this", "each", "all",
        "has", "have", "had", "been", "are", "were", "was", "be", "being", "but", "into", "about", "above",
        "across", "after", "before", "between", "both", "during", "either", "neither", "only", "other", "same",
        "some", "such", "through", "under", "until", "while", "you", "your",
    }
    missing = required_stopwords - COMMON_STOPWORDS
    assert not missing, f"Missing required stopwords: {missing}"


def test_theme_category_mapping_definitions() -> None:
    """Verify THEME_CATEGORY_MAPPING is defined in both domain and application modules with required specs."""
    assert THEME_CATEGORY_MAPPING is DOMAIN_THEME_CATEGORY_MAPPING

    expected_themes = {
        "SHORT_INTEREST": {
            "categories": ["NEWS", "PRICE_VOLUME"],
            "keywords": ["short_interest", "shares_sold_short", "borrow_fee", "short_position", "utilization"],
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
        assert theme in THEME_CATEGORY_MAPPING, f"Theme {theme} missing from THEME_CATEGORY_MAPPING"
        entry = THEME_CATEGORY_MAPPING[theme]
        for cat in spec["categories"]:
            assert cat in entry["categories"], f"Category {cat} missing in {theme}"
        if "keywords" in spec:
            for kw in spec["keywords"]:
                assert kw in entry.get("keywords", []), f"Keyword {kw} missing in {theme}"


def test_thematic_mapping_and_adaptive_quota_alternative_short_interest() -> None:
    """Test Alternative / Short Interest theme:

    - Maps to NEWS and PRICE_VOLUME categories.
    - Quota: Target Alternative >= 55%, Price/Volume >= 25%, Group >= 15% (capped at 2), Fundamental = 0%.
    - Irrelevant fundamental fields (e.g. fn_op_lease_*) are NOT forced into selected fields.
    """
    fields = [
        # Target Alternative fields (NEWS category or short interest keywords)
        CatalogField(name="short_interest", category="NEWS", description="Short interest ratio"),
        CatalogField(name="shares_sold_short", category="NEWS", description="Shares sold short count"),
        CatalogField(name="borrow_fee", category="NEWS", description="Stock borrow fee rate"),
        CatalogField(name="short_position", category="NEWS", description="Aggregated short positions"),
        CatalogField(name="utilization", category="NEWS", description="Lendable shares utilization"),
        CatalogField(name="news_sentiment", category="NEWS", description="Sentiment from news articles"),
        CatalogField(name="news_volume", category="NEWS", description="News coverage volume"),
        CatalogField(name="sent_buzz", category="NEWS", description="Buzz index"),
        CatalogField(name="media_count", category="NEWS", description="Media mentions count"),
        CatalogField(name="short_squeeze_risk", category="NEWS", description="Short squeeze risk indicator"),
        CatalogField(name="social_sentiment", category="SOCIAL_MEDIA", description="Social sentiment score"),
        CatalogField(name="analyst_rating", category="ANALYST", description="Consensus analyst rating"),
        # Price Volume fields
        CatalogField(name="close", category="PRICE_VOLUME", description="Closing price"),
        CatalogField(name="open", category="PRICE_VOLUME", description="Opening price"),
        CatalogField(name="volume", category="PRICE_VOLUME", description="Trading volume"),
        CatalogField(name="returns", category="PRICE_VOLUME", description="Daily stock return"),
        CatalogField(name="adv20", category="PRICE_VOLUME", description="20d average volume"),
        CatalogField(name="vwap", category="PRICE_VOLUME", description="Volume weighted average price"),
        # Classification / Group fields
        CatalogField(name="subindustry", category="CLASSIFICATION", data_type="group", description="GICS Subindustry"),
        CatalogField(name="sector", category="CLASSIFICATION", data_type="group", description="GICS Sector"),
        CatalogField(name="industry", category="CLASSIFICATION", data_type="group", description="GICS Industry"),
        # Irrelevant Fundamental fields
        CatalogField(name="fn_op_lease_min_pay_due_after_5y_a", category="FUNDAMENTAL", description="Operating lease min pay after 5y"),
        CatalogField(name="fnd2_a_dbplannpicbnfcst", category="FUNDAMENTAL", description="Defined benefit plan pension cost"),
        CatalogField(name="fnd_capex", category="FUNDAMENTAL", description="Capital expenditures"),
        CatalogField(name="fnd_debt_to_equity", category="FUNDAMENTAL", description="Debt to equity ratio"),
        CatalogField(name="fnd_goodwill", category="FUNDAMENTAL", description="Goodwill impairment"),
    ]
    catalog = BrainCatalog(
        catalog_version="test_thematic",
        fields=fields,
        operators=[CatalogOperator(name="ts_rank", min_args=2, max_args=2)],
    )

    packet = _make_packet(
        hypothesis="Stocks with sudden spikes in short interest and lendable shares utilization experience negative drift",
        target_categories=["SHORT_INTEREST"],
    )

    selected = retrieve_semantic_fields(catalog, packet, min_fields=10, max_fields=20)
    assert 10 <= len(selected) <= 20

    # Strict Quota Checks:
    # Target Alternative should be >= 55% (>= 11 fields for 20, or >= 55% of selected)
    alt_fields = {"short_interest", "shares_sold_short", "borrow_fee", "short_position", "utilization",
                  "news_sentiment", "news_volume", "sent_buzz", "media_count", "short_squeeze_risk",
                  "social_sentiment", "analyst_rating"}
    alt_count = sum(1 for f in selected if f in alt_fields)
    assert alt_count >= round(0.55 * len(selected)), f"Target Alt count {alt_count} < 55% of {len(selected)}"

    # Price / Volume should be >= 25%
    pv_fields = {"close", "open", "volume", "returns", "adv20", "vwap"}
    pv_count = sum(1 for f in selected if f in pv_fields)
    assert pv_count >= round(0.25 * len(selected)), f"PV count {pv_count} < 25% of {len(selected)}"

    # Group fields should be >= 15% and capped at 2
    group_fields = {"subindustry", "sector", "industry"}
    group_count = sum(1 for f in selected if f in group_fields)
    assert 1 <= group_count <= 2

    # Irrelevant fundamental fields must NOT be forced (Fundamental quota = 0%)
    irrelevant_funds = {"fn_op_lease_min_pay_due_after_5y_a", "fnd2_a_dbplannpicbnfcst", "fnd_capex", "fnd_debt_to_equity", "fnd_goodwill"}
    fund_selected = [f for f in selected if f in irrelevant_funds]
    assert not fund_selected, f"Irrelevant fundamental fields were unexpectedly selected: {fund_selected}"


def test_alternative_quota_does_not_leak_unrelated_categories() -> None:
    """Short-interest quota must not silently turn analyst/options/ESG fields into proxies."""
    fields = [
        CatalogField(name="short_interest", category="NEWS", description="Short interest ratio"),
        CatalogField(name="borrow_fee", category="NEWS", description="Stock borrow fee rate"),
        CatalogField(name="news_sentiment", category="NEWS", description="News sentiment"),
        CatalogField(name="analyst_rating", category="ANALYST", description="Consensus analyst rating"),
        CatalogField(name="option_gamma", category="OPTIONS", description="Dealer option gamma exposure"),
        CatalogField(name="esg_score", category="ESG", description="Environmental social governance score"),
        CatalogField(name="close", category="PRICE_VOLUME", description="Closing price"),
        CatalogField(name="volume", category="PRICE_VOLUME", description="Trading volume"),
        CatalogField(name="sector", category="CLASSIFICATION", data_type="group", description="Sector"),
        CatalogField(name="industry", category="CLASSIFICATION", data_type="group", description="Industry"),
    ]
    catalog = BrainCatalog(
        catalog_version="short-interest-leakage-regression",
        fields=fields,
        operators=[CatalogOperator(name="rank", min_args=1, max_args=1)],
    )
    packet = _make_packet(hypothesis="Short interest pressure", target_categories=["SHORT_INTEREST"])

    selected = retrieve_semantic_fields(catalog, packet, min_fields=1, max_fields=8)

    assert "short_interest" in selected
    assert "borrow_fee" in selected
    assert not {"analyst_rating", "option_gamma", "esg_score"}.intersection(selected)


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
    pv_names = {"close", "open", "high", "low", "volume", "returns", "vwap", "adv20", "adv60", "turnover", "cap", "sharesout", "split"}
    pv_count = sum(1 for f in selected if f in pv_names)
    assert pv_count >= round(0.60 * len(selected)), f"PV count {pv_count} < 60% of {len(selected)}"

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
    fund_names = {"sales", "equity", "assets", "liabilities", "debt", "ebitda", "operating_income", "cashflow_op", "capex", "retained_earnings"}
    fund_count = sum(1 for f in selected if f in fund_names)
    assert fund_count >= round(0.35 * len(selected)), f"Fundamental count {fund_count} < 35% of {len(selected)}"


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
        assert ex.lower() not in selected_lower, f"Excluded field '{ex}' was unexpectedly selected: {selected}"

def test_short_interest_fails_closed_without_mandatory_drivers() -> None:
    fields = [
        CatalogField(name="news_sentiment", category="NEWS", description="News sentiment"),
        CatalogField(name="close", category="PRICE_VOLUME", description="Closing price"),
        CatalogField(name="volume", category="PRICE_VOLUME", description="Trading volume"),
    ]
    catalog = BrainCatalog(catalog_version="mandatory-driver-test", fields=fields, operators=[CatalogOperator(name="ts_rank", min_args=2, max_args=2)])
    packet = _make_packet(hypothesis="Short interest pressure", target_categories=["SHORT_INTEREST"])
    selected = retrieve_semantic_fields(catalog, packet, min_fields=1, max_fields=3)
    assert selected.telemetry["catalog_supported"] is False
    assert selected.telemetry["is_supported"] is False
    assert selected.telemetry["mandatory_status"]["SHORT_INTEREST"] is False
    assert selected.telemetry["rejected_alternatives"]


def test_selection_emits_field_scores_and_quota_counters() -> None:
    fields = [
        CatalogField(name="short_interest", category="NEWS", description="Short interest ratio"),
        CatalogField(name="days_to_cover", category="NEWS", description="Days to cover short interest"),
        CatalogField(name="borrow_utilization", category="NEWS", description="Borrow utilization"),
        CatalogField(name="short_volume", category="PRICE_VOLUME", description="Short sale volume concentration"),
    ]
    catalog = BrainCatalog(catalog_version="telemetry-test", fields=fields, operators=[CatalogOperator(name="ts_rank", min_args=2, max_args=2)])
    packet = _make_packet(hypothesis="Short interest pressure", target_categories=["SHORT_INTEREST"])
    selected = retrieve_semantic_fields(catalog, packet, min_fields=1, max_fields=4)
    assert set(selected.telemetry["field_scores"]) == set(selected)
    assert all("matched_proxy" in item and "mandatory" in item for item in selected.telemetry["field_scores"].values())
    assert "quota_counters" in selected.telemetry


def test_compute_semantic_compatibility_with_theme_mapping() -> None:
    """Verify compute_semantic_compatibility properly recognizes mapped categories for abstract themes."""
    from brain_research.application.context_compiler import (
        compute_semantic_compatibility,
    )

    fields = [
        CatalogField(name="short_interest", category="NEWS", description="Short interest ratio"),
        CatalogField(name="borrow_fee", category="NEWS", description="Borrow fee rate"),
        CatalogField(name="close", category="PRICE_VOLUME", description="Closing price"),
    ]
    catalog = BrainCatalog(
        catalog_version="compat_test",
        fields=fields,
        operators=[CatalogOperator(name="ts_rank", min_args=2, max_args=2)],
    )

    result = compute_semantic_compatibility(
        target_keywords=["short_interest", "borrow_fee"],
        target_categories=["SHORT_INTEREST"],
        selected_field_names=["short_interest", "borrow_fee", "close"],
        catalog=catalog,
    )

    assert result["is_supported"] is True
    assert result["compatibility_score"] >= 0.80
    assert "short_interest" in result["matched_proxies"]
    assert "borrow_fee" in result["matched_proxies"]
    assert not result["unmatched_proxies"]
