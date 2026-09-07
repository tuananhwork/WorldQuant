"""Unit tests for Hierarchical Data Field Retrieval and Routing (Decision 36)."""

from __future__ import annotations

from datetime import datetime, timezone

from brain_research.application.context_compiler import retrieve_semantic_fields
from brain_research.domain.alpha import BrainCatalog, CatalogField, CatalogOperator
from brain_research.domain.models import (
    EvidenceQuality,
    ExpectedDirection,
    FalsificationCriterion,
    Horizon,
    HorizonUnit,
    HypothesisFormulation,
    ResearchClaim,
    ResearchPacket,
)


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
            FalsificationCriterion(metric="sharpe", operator="<", threshold=1.25, window="in-sample"),
            FalsificationCriterion(metric="turnover", operator=">", threshold=0.70, window="in-sample"),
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
