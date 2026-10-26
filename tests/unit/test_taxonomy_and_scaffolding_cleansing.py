"""Tests for ADR-135: Information Retrieval Scaffolding Cleansing and Structural Taxonomy Separation."""

from datetime import datetime, timezone

from brain_research.application.context_compiler import retrieve_semantic_fields
from brain_research.application.context_compiler_support import (
    DOMAIN_SCAFFOLDING_STOPWORDS,
)
from brain_research.application.generation import _format_prompt_fields
from brain_research.domain.alpha import default_catalog
from brain_research.domain.alpha_default_catalog import CatalogField
from brain_research.domain.models_research import ResearchClaim, ResearchPacket


def _make_scaffolding_packet() -> ResearchPacket:
    claim = ResearchClaim(
        claim_id="claim-scaffold-1",
        text="Sample claim",
        source_ids=["src-1"],
        as_of=datetime.now(timezone.utc),
        leakage_checked=True,
    )
    return ResearchPacket(
        packet_id="pkt-scaffold-1",
        source_manifest=["src-1"],
        claims=[claim],
        created_at=datetime.now(timezone.utc),
        hypothesis=(
            "Within the US TOP3000 universe, equities experiencing acute short-term "
            "negative return dislocations accompanied by abnormal trading volume and "
            "sharp surges in short-dated implied volatility skew exhibit predictable positive "
            "cross-sectional abnormal returns over a 5-day holding horizon."
        ),
        target_categories=["Price Volume", "Option", "Analyst"],
        target_field_keywords=["returns", "volume", "implied_volatility_mean_skew_30"],
    )


def test_domain_scaffolding_stopwords_defined_and_excludes_environment_terms():
    """Verify that DOMAIN_SCAFFOLDING_STOPWORDS contains execution environment tokens."""
    for term in ["top3000", "universe", "equities", "holding", "horizon"]:
        assert term in DOMAIN_SCAFFOLDING_STOPWORDS


def test_subindustry_prioritized_over_vendor_cluster_even_when_query_has_top3000_sector():
    """Verify that subindustry is selected ahead of pv13_h_min10_top3000_sector

    even when the research hypothesis query contains 'top3000' and 'sector'.
    """
    base_cat = default_catalog()

    fields = [
        # GICS canonical classifications
        CatalogField(
            name="subindustry",
            category="Classification",
            data_type="group",
            description="GICS Sub-Industry classification",
            coverage=1.00,
        ),
        CatalogField(
            name="industry",
            category="Classification",
            data_type="group",
            description="GICS Industry classification",
            coverage=1.00,
        ),
        CatalogField(
            name="sector",
            category="Classification",
            data_type="group",
            description="GICS Sector classification",
            coverage=1.00,
        ),
        CatalogField(
            name="market",
            category="Classification",
            data_type="group",
            description="Market classification",
            coverage=1.00,
        ),
        # Vendor experimental relationship cluster with 'top3000' and 'sector' in name
        CatalogField(
            name="pv13_h_min10_top3000_sector",
            category="Price Volume",
            subcategory="Relationship",
            data_type="group",
            description="Grouping fields for top 3000 revere hierarchy",
            coverage=1.00,
        ),
        # Normal feature fields
        CatalogField(
            name="returns",
            category="Price Volume",
            description="Daily returns",
            coverage=1.00,
        ),
        CatalogField(
            name="volume",
            category="Price Volume",
            description="Daily volume",
            coverage=1.00,
        ),
        CatalogField(
            name="implied_volatility_mean_skew_30",
            category="Option",
            description="Implied volatility skew 30 days",
            coverage=0.95,
        ),
    ]

    catalog = base_cat.model_copy(update={"fields": fields})
    packet = _make_scaffolding_packet()

    selected = retrieve_semantic_fields(
        catalog=catalog,
        packet=packet,
        min_fields=4,
        max_fields=6,
        min_coverage=0.65,
        target_keywords=packet.target_field_keywords,
        target_categories=packet.target_categories,
    )

    selected_names = [getattr(f, "name", str(f)) for f in selected]

    # subindustry MUST be selected as the primary group classification
    assert "subindustry" in selected_names, (
        f"subindustry was omitted in favor of vendor cluster: {selected_names}"
    )
    # pv13_h_min10_top3000_sector MUST NOT be preferred over canonical subindustry
    if (
        "pv13_h_min10_top3000_sector" in selected_names
        and "subindustry" in selected_names
    ):
        assert selected_names.index("subindustry") < selected_names.index(
            "pv13_h_min10_top3000_sector"
        )


def test_format_prompt_fields_anchors_canonical_groupings_in_slots():
    """Verify that _format_prompt_fields anchors subindustry, industry, sector, market in Grouping Classification slot."""
    catalog = default_catalog()
    test_fields = [
        "returns",
        "volume",
        "cap",
        "beta_last_30_days_spy",
        "pv13_h_min10_top3000_sector",
    ]

    formatted = _format_prompt_fields(catalog, test_fields)

    assert "Grouping Classification:" in formatted
    # Canonical GICS groupings must be present in the slot guidance
    assert "subindustry" in formatted
    assert "industry" in formatted
    assert "sector" in formatted
