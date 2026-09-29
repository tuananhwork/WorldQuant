"""Tests for ADR-130: Dynamic Opportunity Allocation, Slot-Based Field Curation, and Horizon Alignment."""

from datetime import datetime, timezone

from brain_research.application.context_compiler import retrieve_semantic_fields
from brain_research.application.generation import _format_prompt_fields
from brain_research.application.manager import ResearchManager
from brain_research.domain.alpha import default_catalog
from brain_research.domain.models import (
    Horizon,
    HorizonUnit,
    ResearchClaim,
    ResearchGoal,
    ResearchPacket,
)


def _make_test_packet(*, categories=None, keywords=None, horizon_val=None) -> ResearchPacket:
    claim = ResearchClaim(
        claim_id="claim-test-1",
        text="Sample claim text",
        source_ids=["src-test-1"],
        as_of=datetime.now(timezone.utc),
        leakage_checked=True,
    )
    horizon_obj = (
        Horizon(value=horizon_val, unit=HorizonUnit.DAYS) if horizon_val is not None else None
    )
    return ResearchPacket(
        packet_id="pkt-test-adr130",
        source_manifest=["src-test-1"],
        claims=[claim],
        created_at=datetime.now(timezone.utc),
        hypothesis="Downside variance risk premium induces return reversals",
        target_categories=categories or ["Option", "Price Volume"],
        target_field_keywords=keywords or ["implied_volatility", "put_call_ratio"],
        horizon=horizon_obj,
    )


def test_dynamic_opportunity_allocation_blends_packet_keywords():
    """Verify that ResearchManager.allocate enriches the chosen opportunity with categories and keywords from ResearchPacket."""
    catalog = default_catalog()
    manager = ResearchManager()
    goal = ResearchGoal(goal_id="goal-test", description="Test goal")

    packet = _make_test_packet(
        categories=["Option", "Price Volume"],
        keywords=["implied_volatility", "put_call_ratio"],
    )

    alloc = manager.allocate(
        goal=goal,
        hypotheses=[],
        experiments=[],
        preferred_theme="MACRO_CROSS_ASSET",
        packet=packet,
        catalog=catalog,
    )

    meta = alloc.metadata or {}
    categories = meta.get("target_categories", [])
    keywords = meta.get("target_keywords", [])

    # Must retain packet's categories and keywords without being completely overwritten by template
    assert any("option" in str(c).lower() for c in categories), f"Option category missing: {categories}"
    assert any("implied_volatility" in str(k).lower() for k in keywords), f"implied_volatility missing: {keywords}"
    # Must also retain template categories/keywords (Model, beta)
    assert any("model" in str(c).lower() or "price" in str(c).lower() for c in categories)


def test_prompt_fields_formatted_with_structural_slots():
    """Verify that _format_prompt_fields categorizes fields into functional structural slots."""
    catalog = default_catalog()
    test_fields = [
        "returns",
        "volume",
        "cap",
        "unsystematic_risk_last_30_days",
        "beta_last_30_days_spy",
        "subindustry",
    ]

    formatted = _format_prompt_fields(catalog, test_fields)

    assert "FUNCTIONAL STRUCTURAL SLOTS" in formatted
    assert "Core Signal:" in formatted
    assert "Scale Denominator:" in formatted
    assert "Regime Risk Filter:" in formatted
    assert "Grouping Classification:" in formatted

    # Core signal slot should include price/volume return fields
    assert "returns" in formatted
    # Scale denominator slot should include cap
    assert "cap" in formatted
    # Regime risk filter should include unsystematic/beta risk fields
    assert "unsystematic_risk_last_30_days" in formatted or "beta_last_30_days_spy" in formatted
    # Grouping should include subindustry
    assert "subindustry" in formatted


def test_horizon_frequency_alignment_prefers_daily_fields_for_short_horizon():
    """Verify that retrieve_semantic_fields prioritizes daily fields when packet has short holding horizon."""
    catalog = default_catalog()
    packet = _make_test_packet(
        categories=["Price Volume", "Fundamental"],
        keywords=["returns", "volume", "sales", "ebitda"],
        horizon_val=3,
    )

    fields = retrieve_semantic_fields(
        catalog=catalog,
        packet=packet,
        min_fields=10,
        max_fields=15,
        region="USA",
        delay=1,
        universe="TOP3000",
    )

    field_names = [getattr(f, "name", str(f)) for f in fields]
    # For a 3-day horizon, daily market fields (returns, volume) must be selected
    assert "returns" in field_names or "volume" in field_names
    # Daily market fields should be prominently present
    daily_count = sum(1 for name in field_names if name in ("returns", "volume", "high", "low", "vwap", "open", "close"))
    assert daily_count >= 1
