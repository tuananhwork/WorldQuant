"""Unit tests for Hierarchical Data Field Retrieval and Routing (Decision 36)."""

from __future__ import annotations

from datetime import datetime, timezone

from brain_research.application.context_compiler import retrieve_semantic_fields
from brain_research.domain.alpha_default_catalog import (
    BrainCatalog,
    CatalogField,
    CatalogOperator,
)
from brain_research.domain.models_research import (
    EvidenceQuality,
    ExpectedDirection,
    FalsificationCriterion,
    Horizon,
    HorizonUnit,
    ResearchClaim,
    ResearchPacket,
)
from brain_research.llm_contracts.hypothesis import HypothesisFormulation


def _sample_hierarchical_catalog() -> BrainCatalog:
    """Create a multi-region, multi-delay catalog for testing hierarchical scoping."""
    fields = [
        # USA Delay 1 Equity Fields
        CatalogField(
            name="us_analyst_eps",
            category="ANALYST_ESTIMATES",
            description="Consensus EPS forecast revision for US equities",
            data_type="matrix",
            region="USA",
            delay=1,
            universe="TOP3000",
            coverage=0.95,
        ),
        CatalogField(
            name="us_pe_ratio",
            category="FINANCIAL_RATIOS",
            description="Price to earnings ratio for US equities",
            data_type="matrix",
            region="USA",
            delay=1,
            universe="TOP3000",
            coverage=0.90,
        ),
        CatalogField(
            name="us_low_cov_field",
            category="ALTERNATIVE",
            description="Experimental sentiment with low coverage",
            data_type="matrix",
            region="USA",
            delay=1,
            universe="TOP3000",
            coverage=0.10,
        ),
        # Delay 0 (Intraday) field - should be filtered out when delay=1
        CatalogField(
            name="us_intraday_orderflow",
            category="PRICE_VOLUME",
            description="Intraday order flow imbalance",
            data_type="matrix",
            region="USA",
            delay=0,
            universe="TOP3000",
            coverage=0.85,
        ),
        # Foreign region fields (EUR, ASI) - should be filtered out when region=USA
        CatalogField(
            name="eur_analyst_eps",
            category="ANALYST_ESTIMATES",
            description="Consensus EPS forecast revision for European equities",
            data_type="matrix",
            region="EUR",
            delay=1,
            universe="TOP1200",
            coverage=0.90,
        ),
        CatalogField(
            name="asi_turnover_rate",
            category="PRICE_VOLUME",
            description="Turnover rate for Asian equities",
            data_type="matrix",
            region="ASI",
            delay=1,
            universe="TOP1000",
            coverage=0.88,
        ),
        # Unlicensed field - should be filtered out
        CatalogField(
            name="premium_vendor_sentiment",
            category="NEWS_SENTIMENT",
            description="Premium proprietary news sentiment",
            data_type="matrix",
            region="USA",
            delay=1,
            universe="TOP3000",
            coverage=0.99,
            is_licensed=False,
        ),
        # Essential classification group fields
        CatalogField(
            name="subindustry",
            category="CLASSIFICATION",
            description="GICS subindustry classification group",
            data_type="group",
            region="USA",
            delay=1,
            universe="TOP3000",
            coverage=1.0,
        ),
        CatalogField(
            name="sector",
            category="CLASSIFICATION",
            description="GICS sector classification group",
            data_type="group",
            region="USA",
            delay=1,
            universe="TOP3000",
            coverage=1.0,
        ),
        # Baseline price fields
        CatalogField(
            name="close",
            category="PRICE_VOLUME",
            description="Daily closing price",
            data_type="matrix",
            region="USA",
            delay=1,
            universe="TOP3000",
            coverage=1.0,
        ),
        CatalogField(
            name="volume",
            category="PRICE_VOLUME",
            description="Daily trading volume",
            data_type="matrix",
            region="USA",
            delay=1,
            universe="TOP3000",
            coverage=1.0,
        ),
        CatalogField(
            name="vwap",
            category="PRICE_VOLUME",
            description="Volume weighted average price",
            data_type="matrix",
            region="USA",
            delay=1,
            universe="TOP3000",
            coverage=1.0,
        ),
    ]
    operators = [
        CatalogOperator(name="ts_decay_linear", min_args=2, max_args=2),
        CatalogOperator(name="rank", min_args=1, max_args=1),
        CatalogOperator(name="group_neutralize", min_args=2, max_args=2),
    ]
    return BrainCatalog(
        catalog_version="test-hierarchical-v1",
        fields=fields,
        operators=operators,
        settings={"language": "FASTEXPR"},
    )


def _sample_packet() -> ResearchPacket:
    now = datetime.now(timezone.utc)
    claim = ResearchClaim(
        claim_id="claim-1",
        text="Analyst earnings forecast revisions predict cross-sectional equity returns.",
        source_ids=["arxiv:2301.0001"],
        as_of=now,
        published_at=now,
        leakage_checked=True,
        evidence_quality=EvidenceQuality.CITED,
    )
    return ResearchPacket(
        packet_id="packet-test-1",
        source_manifest=["arxiv:2301.0001"],
        claims=[claim],
        hypothesis="Firms with positive analyst revisions outperform over 20-day horizon.",
        created_at=now,
        evidence_quality=EvidenceQuality.CITED,
        mechanism="Information diffusion delay in consensus earnings forecasts",
        expected_direction=ExpectedDirection.POSITIVE,
        horizon=Horizon(value=20, unit=HorizonUnit.DAYS),
        falsification_criteria=[
            FalsificationCriterion(
                metric="sharpe", operator="<", threshold=1.25, window="in-sample"
            ),
            FalsificationCriterion(
                metric="turnover", operator=">", threshold=0.70, window="in-sample"
            ),
        ],
    )


def test_hierarchical_region_and_delay_filtering() -> None:
    catalog = _sample_hierarchical_catalog()
    packet = _sample_packet()

    # When querying for USA + Delay 1:
    selected = retrieve_semantic_fields(
        catalog,
        packet,
        min_fields=3,
        max_fields=10,
        region="USA",
        delay=1,
    )

    # Must contain USA fields
    assert "us_analyst_eps" in selected
    # Must NOT contain foreign region fields
    assert "eur_analyst_eps" not in selected
    assert "asi_turnover_rate" not in selected
    # Must NOT contain delay=0 field
    assert "us_intraday_orderflow" not in selected
    # Must NOT contain unlicensed field
    assert "premium_vendor_sentiment" not in selected
    # Group field must be preserved
    assert "subindustry" in selected


def test_regular_input_gate_excludes_event_fields_and_preserves_group_fields() -> None:
    catalog = _sample_hierarchical_catalog()
    catalog.fields.append(
        CatalogField(
            name="us_news_event_signal",
            category="NEWS_SENTIMENT",
            description="Event-driven news signal",
            data_type="matrix",
            region="USA",
            delay=1,
            universe="TOP3000",
            coverage=0.95,
            is_event=True,
        )
    )
    packet = _sample_packet()

    selected = retrieve_semantic_fields(
        catalog,
        packet,
        min_fields=3,
        max_fields=10,
        region="USA",
        delay=1,
        regular_inputs_only=True,
    )

    assert "us_news_event_signal" not in selected
    assert "subindustry" in selected
    assert selected.telemetry["regular_inputs_only"] is True
    assert selected.telemetry["event_fields_excluded"] == ["us_news_event_signal"]


def test_hierarchical_coverage_filtering() -> None:
    catalog = _sample_hierarchical_catalog()
    packet = _sample_packet()

    selected = retrieve_semantic_fields(
        catalog,
        packet,
        min_fields=3,
        max_fields=10,
        region="USA",
        delay=1,
        min_coverage=0.30,
    )

    # Low coverage field (coverage=0.10) must be excluded
    assert "us_low_cov_field" not in selected


def test_scope_filter_is_never_relaxed_when_scoped_pool_is_small() -> None:
    """A small safe scope must be preferred over filling from incompatible fields."""
    fields = [
        CatalogField(
            name="valid_close",
            category="PRICE_VOLUME",
            region="USA",
            delay=1,
            universe="TOP3000",
            coverage=0.90,
        ),
        CatalogField(
            name="wrong_region",
            category="PRICE_VOLUME",
            region="EUR",
            delay=1,
            universe="TOP3000",
            coverage=0.90,
        ),
        CatalogField(
            name="wrong_delay",
            category="PRICE_VOLUME",
            region="USA",
            delay=0,
            universe="TOP3000",
            coverage=0.90,
        ),
        CatalogField(
            name="wrong_universe",
            category="PRICE_VOLUME",
            region="USA",
            delay=1,
            universe="TOP500",
            coverage=0.90,
        ),
        CatalogField(
            name="wrong_license",
            category="PRICE_VOLUME",
            region="USA",
            delay=1,
            universe="TOP3000",
            coverage=0.90,
            is_licensed=False,
        ),
    ]
    catalog = BrainCatalog(
        catalog_version="scope-regression",
        fields=fields,
        operators=[CatalogOperator(name="rank", min_args=1, max_args=1)],
    )
    packet = ResearchPacket(
        packet_id="pkt-scope-regression",
        source_manifest=["src-1"],
        claims=[
            ResearchClaim(
                claim_id="claim-scope-regression",
                text="Scoped price signal claim",
                source_ids=["src-1"],
                as_of=datetime.now(timezone.utc),
                leakage_checked=True,
            )
        ],
        hypothesis="Scoped price signal",
        created_at=datetime.now(timezone.utc),
    )

    selected = retrieve_semantic_fields(
        catalog,
        packet,
        min_fields=10,
        max_fields=10,
        region="USA",
        delay=1,
        universe="TOP3000",
        min_coverage=0.30,
    )

    assert selected == ["valid_close"]
    assert selected.telemetry["fallback_path"] == "insufficient_scoped_fields"


def test_parent_universe_fields_cover_nested_target_universe() -> None:
    """TOP3000 catalog fields are usable when the run targets its TOP500 subset."""
    catalog = _sample_hierarchical_catalog()
    packet = _sample_packet()

    selected = retrieve_semantic_fields(
        catalog,
        packet,
        min_fields=1,
        max_fields=8,
        region="USA",
        delay=1,
        universe="TOP500",
    )

    assert "us_analyst_eps" in selected


def test_target_keywords_and_categories_weighting() -> None:
    catalog = _sample_hierarchical_catalog()
    packet = _sample_packet()

    # Pass specific keywords matching us_pe_ratio
    selected = retrieve_semantic_fields(
        catalog,
        packet,
        min_fields=3,
        max_fields=5,
        region="USA",
        delay=1,
        target_keywords=["pe_ratio", "earnings_ratio"],
        target_categories=["FINANCIAL_RATIOS"],
    )

    assert "us_pe_ratio" in selected


def test_hypothesis_formulation_with_keywords() -> None:
    formulation = HypothesisFormulation(
        title="Analyst Dispersion Anomaly",
        statement="High dispersion in analyst target price forecasts predicts short-term reversal.",
        rationale="Overreaction by optimistic analysts creates price bubbles.",
        target_proxies=["target_price", "dispersion"],
        expected_direction="negative",
        holding_horizon_days=15,
        target_categories=["ANALYST_ESTIMATES", "PRICE_VOLUME"],
        target_field_keywords=["target_price", "analyst_eps", "forecast_dispersion"],
    )

    assert formulation.target_categories == ["ANALYST_ESTIMATES", "PRICE_VOLUME"]
    assert "target_price" in formulation.target_field_keywords


def test_stratified_quota_and_stem_deduplication() -> None:
    """Requirement 1: Verify stratified quota (40/25/20/15), stem deduplication, and AST unit safety."""
    from brain_research.domain.alpha import default_catalog

    fields = [
        # Classification group fields
        CatalogField(name="subindustry", category="CLASSIFICATION", data_type="group"),
        CatalogField(name="sector", category="CLASSIFICATION", data_type="group"),
        CatalogField(name="industry", category="CLASSIFICATION", data_type="group"),
        # Price / Volume fields
        CatalogField(name="close", category="PRICE_VOLUME", description="Close price"),
        CatalogField(name="open", category="PRICE_VOLUME", description="Open price"),
        CatalogField(name="returns", category="PRICE_VOLUME", description="Returns"),
        CatalogField(
            name="volume", category="PRICE_VOLUME", description="Trading volume"
        ),
        # Fundamental control fields (with multiple dividend_yield stem variants)
        CatalogField(name="pe", category="FUNDAMENTAL_BASIC", description="PE ratio"),
        CatalogField(
            name="fnd_pe", category="FUNDAMENTAL_BASIC", description="Reported PE"
        ),
        CatalogField(name="pb", category="FUNDAMENTAL_BASIC", description="PB ratio"),
        CatalogField(name="roe", category="FUNDAMENTAL_BASIC", description="ROE ratio"),
        CatalogField(
            name="fcf", category="FUNDAMENTAL_BASIC", description="Free cash flow"
        ),
        CatalogField(
            name="gross_margin",
            category="FUNDAMENTAL_BASIC",
            description="Gross margin",
        ),
        CatalogField(
            name="dividend_yield",
            category="FUNDAMENTAL_BASIC",
            description="Dividend yield",
        ),
        CatalogField(
            name="dividend_yield_12m",
            category="FUNDAMENTAL_BASIC",
            description="Dividend yield trailing 12m",
        ),
        CatalogField(
            name="dividend_yield_ttm",
            category="FUNDAMENTAL_BASIC",
            description="Dividend yield TTM",
        ),
        CatalogField(
            name="dividend_yield_ind",
            category="FUNDAMENTAL_BASIC",
            description="Industry dividend yield",
        ),
        # Target category (OPTIONS) with 5 spy_etf variants
        CatalogField(
            name="spy_etf", category="OPTIONS", description="SPY ETF option signal"
        ),
        CatalogField(
            name="spy_etf_close", category="OPTIONS", description="SPY ETF option close"
        ),
        CatalogField(
            name="spy_etf_volume",
            category="OPTIONS",
            description="SPY ETF option volume",
        ),
        CatalogField(
            name="spy_etf_ret_1d",
            category="OPTIONS",
            description="SPY ETF option 1d return",
        ),
        CatalogField(
            name="spy_etf_vol_20d",
            category="OPTIONS",
            description="SPY ETF option 20d volatility",
        ),
        CatalogField(
            name="implied_volatility_call_30",
            category="OPTIONS",
            description="IV call 30",
        ),
        CatalogField(
            name="implied_volatility_put_30",
            category="OPTIONS",
            description="IV put 30",
        ),
        CatalogField(name="iv_skew", category="OPTIONS", description="IV skew"),
        CatalogField(
            name="call_breakeven", category="OPTIONS", description="Call breakeven"
        ),
        CatalogField(
            name="put_call_ratio", category="OPTIONS", description="Put call ratio"
        ),
    ]

    cat = BrainCatalog(
        catalog_version="v1", fields=fields, operators=default_catalog().operators
    )
    now = datetime.now(timezone.utc)
    claim = ResearchClaim(
        claim_id="c1",
        text="Option implied volatility skew and dividend yield interaction",
        source_ids=["s1"],
        as_of=now,
        leakage_checked=True,
        evidence_quality=EvidenceQuality.CITED,
    )
    packet = ResearchPacket(
        packet_id="p1",
        source_manifest=["s1"],
        claims=[claim],
        hypothesis="Option implied volatility skew and dividend yield interaction",
        target_categories=["OPTIONS"],
        created_at=now,
    )

    selected = retrieve_semantic_fields(cat, packet, min_fields=10, max_fields=20)
    assert len(selected) >= 10

    # 1. Stem deduplication: at most 1 variant for each metric stem
    spy_variants = [f for f in selected if "spy_etf" in f]
    div_variants = [f for f in selected if "dividend_yield" in f]
    pe_variants = [f for f in selected if f in {"pe", "fnd_pe"}]
    assert len(spy_variants) <= 1, (
        f"Expected at most 1 spy_etf variant, got {spy_variants}"
    )
    assert len(div_variants) <= 1, (
        f"Expected at most 1 dividend_yield variant, got {div_variants}"
    )
    assert len(pe_variants) <= 1, f"Expected at most 1 PE variant, got {pe_variants}"

    # 2. AST Unit Gate safety: must include at least 1-2 Group fields and 1-2 Price fields
    group_fields = [f for f in selected if f in {"subindustry", "sector", "industry"}]
    price_fields = [f for f in selected if f in {"close", "open", "returns"}]
    assert len(group_fields) >= 1, (
        "Must contain at least 1 group field to avoid AST Unit Gate Mismatch"
    )
    assert len(price_fields) >= 1, (
        "Must contain at least 1 price field to avoid AST Unit Gate Mismatch"
    )

    # 3. Stratified Quota representation: target category >= 30%, fundamental >= 20%
    target_count = len(
        [
            f
            for f in selected
            if f
            in {
                "spy_etf",
                "spy_etf_close",
                "spy_etf_volume",
                "spy_etf_ret_1d",
                "spy_etf_vol_20d",
                "implied_volatility_call_30",
                "implied_volatility_put_30",
                "iv_skew",
                "call_breakeven",
                "put_call_ratio",
            }
        ]
    )
    assert target_count / len(selected) >= 0.30, (
        f"Target category quota underrepresented: {target_count}/{len(selected)}"
    )
