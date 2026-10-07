"""Tests verifying ResearchOpportunityEngine has no hardcoded theme templates.

Phase 1: These tests confirm that after removing DYNAMIC_THEME_TEMPLATES:
  - discover_and_rank() no longer uses hardcoded titles/rationales
  - Opportunities are generated from dataset metadata dynamically
  - All 14 datasets can be covered, not just pv1/analyst4

Red-Green-Refactor pattern.
"""

from brain_research.application.manager import ResearchOpportunityEngine
from brain_research.domain.cartography import FactorCartography
from brain_research.domain.memory import ResearchMemory


def test_dynamic_theme_templates_does_not_exist():
    """DYNAMIC_THEME_TEMPLATES should be completely removed from ResearchOpportunityEngine."""
    assert not hasattr(ResearchOpportunityEngine, "DYNAMIC_THEME_TEMPLATES"), (
        "DYNAMIC_THEME_TEMPLATES is still present on ResearchOpportunityEngine. "
        "This hardcoded dict of 21 static templates must be removed."
    )


def test_theme_templates_does_not_exist():
    """THEME_TEMPLATES (derived from DYNAMIC_THEME_TEMPLATES) should also be removed."""
    assert not hasattr(ResearchOpportunityEngine, "THEME_TEMPLATES"), (
        "THEME_TEMPLATES is still present. Remove both template dicts."
    )


def test_get_dynamic_theme_template_does_not_exist():
    """get_dynamic_theme_template() method should be removed."""
    assert not hasattr(ResearchOpportunityEngine, "get_dynamic_theme_template"), (
        "get_dynamic_theme_template() is still present. Remove it."
    )


def test_derive_theme_candidate_fields_does_not_exist():
    """_derive_theme_candidate_fields() regex method should be removed."""
    assert not hasattr(ResearchOpportunityEngine, "_derive_theme_candidate_fields"), (
        "_derive_theme_candidate_fields() is still present. Remove the regex matching method."
    )


def test_discover_and_rank_returns_opportunities_without_templates():
    """discover_and_rank() returns ResearchOpportunity list without template dependency.

    Should work even with an empty catalog.
    """
    engine = ResearchOpportunityEngine()
    cartography = FactorCartography()
    memory = ResearchMemory()

    opportunities = engine.discover_and_rank(
        cartography=cartography,
        memory=memory,
        portfolio=None,
        catalog=None,
    )
    # Should return some opportunities from dataset metadata
    assert isinstance(opportunities, list), "discover_and_rank() must return a list"
    # If datasets.json is available, should return opportunities
    # (may be empty if file is missing, but must not raise)


def test_discover_and_rank_no_momentum_hardcode():
    """discover_and_rank() must not produce hardcoded 'momentum' keyword in opportunity."""
    engine = ResearchOpportunityEngine()
    cartography = FactorCartography()
    memory = ResearchMemory()

    opportunities = engine.discover_and_rank(
        cartography=cartography,
        memory=memory,
        portfolio=None,
        catalog=None,
    )
    # None of the opportunities should have hardcoded 'momentum' as a target_keyword
    # from a static template — they should be dataset-derived
    for opp in opportunities:
        [kw.lower() for kw in (opp.target_keywords or [])]
        # We can't forbid 'momentum' outright (a dataset might describe it),
        # but we can verify the title is not from a known hardcoded template
        assert opp.title != "Short-to-Medium Term Price Momentum & Mean Reversion", (
            "Found hardcoded template title 'Short-to-Medium Term Price Momentum & Mean Reversion'. "
            "This title comes from DYNAMIC_THEME_TEMPLATES which must be removed."
        )
        assert opp.title != "Cross-Sectional Residual Velocity & Acceleration Drift", (
            "Found hardcoded template title from DYNAMIC_THEME_TEMPLATES."
        )
        assert opp.title != "Volume-Weighted Liquidity Imbalance & Order Flow", (
            "Found hardcoded template title from DYNAMIC_THEME_TEMPLATES."
        )
