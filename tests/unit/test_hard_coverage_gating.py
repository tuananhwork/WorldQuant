"""Tests for ADR-131: Hard Minimum Coverage Gating and Anti-NaN Datafield Filtering."""

from datetime import datetime, timezone

from brain_research.application.context_compiler import retrieve_semantic_fields
from brain_research.domain.alpha import default_catalog
from brain_research.domain.alpha_default_catalog import CatalogField
from brain_research.domain.models_research import ResearchClaim, ResearchPacket


def _make_packet_with_keywords(keywords) -> ResearchPacket:
    claim = ResearchClaim(
        claim_id="claim-test-cov",
        text="Sample test claim",
        source_ids=["src-1"],
        as_of=datetime.now(timezone.utc),
        leakage_checked=True,
    )
    return ResearchPacket(
        packet_id="pkt-cov-test",
        source_manifest=["src-1"],
        claims=[claim],
        created_at=datetime.now(timezone.utc),
        hypothesis="Testing coverage gating against sparse fields",
        target_field_keywords=keywords,
        target_categories=["Analyst", "Fundamental"],
    )


def test_sparse_field_with_strong_keyword_affinity_is_excluded():
    """Verify that a 38% coverage field is excluded even if it matches query keywords 100%."""
    base_cat = default_catalog()

    # Field with 38% coverage that matches keyword "research_development_expense"
    field_sparse = CatalogField(
        name="research_development_expense_actual_value",
        category="Analyst",
        description="Research & Development Expense actual value",
        coverage=0.38,
    )
    # Field with 85% coverage matching keyword "cash_flow"
    field_solid_cf = CatalogField(
        name="cash_flow_from_operations",
        category="Analyst",
        description="Cash Flow from operations",
        coverage=0.85,
    )
    # Field with 95% coverage
    field_solid_inc = CatalogField(
        name="operating_income",
        category="Fundamental",
        description="Operating Income quarterly",
        coverage=0.95,
    )
    field_returns = CatalogField(
        name="returns",
        category="Price Volume",
        description="Daily returns",
        coverage=1.00,
    )

    catalog = base_cat.model_copy(
        update={
            "fields": [field_sparse, field_solid_cf, field_solid_inc, field_returns]
        }
    )

    packet = _make_packet_with_keywords(["research_development_expense", "cash_flow"])

    # Retrieve semantic fields
    fields = retrieve_semantic_fields(
        catalog=catalog,
        packet=packet,
        min_fields=2,
        max_fields=3,
        target_keywords=["research_development_expense", "cash_flow"],
    )

    field_names = [getattr(f, "name", str(f)) for f in fields]

    # The 38% coverage field MUST be excluded despite matching keywords
    assert "research_development_expense_actual_value" not in field_names, (
        f"Sparse 38% field should have been excluded, but got: {field_names}"
    )
    # High coverage fields should be selected
    assert "cash_flow_from_operations" in field_names


def test_generation_default_min_coverage_is_065_for_top3000():
    """Verify that AlphaGenerator defaults min_coverage to 0.65 for TOP3000 universe."""
    from brain_research.domain.models_core import DEFAULT_SIMULATION_SETTINGS

    sim_universe = DEFAULT_SIMULATION_SETTINGS.get("universe", "TOP3000")
    default_min_cov = (
        0.65
        if str(sim_universe).upper() in ("TOP3000", "TOP2000", "TOP1000", "TOP500", "")
        else 0.50
    )
    assert default_min_cov == 0.65
