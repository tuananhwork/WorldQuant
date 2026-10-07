"""Unit tests for ADR-187: Eliminate Rigid FactorTheme Rotation & Enforce Pure Data-Driven Exploration.

Verifies:
1. When theme is None, service._resolve_theme_cross_run does not force a round-robin FactorTheme.
2. manager.py DEFAULT_THEME_CYCLE excludes MACRO_CROSS_ASSET.
3. Opportunity generation in ResearchOpportunityEngine does not generate MACRO_CROSS_ASSET opportunities.
4. PureLLMResearchGenerator accepts theme=None cleanly and builds a prompt without a rigid Target Factor Theme constraint.
"""

from unittest.mock import MagicMock

from brain_research.application.manager import ResearchOpportunityEngine, ThemeSelector
from brain_research.application.research_synthesis import PureLLMResearchGenerator
from brain_research.application.service import AutonomousRunService
from brain_research.config import load_settings
from brain_research.domain.alpha import default_catalog
from brain_research.domain.cartography import FactorCartography, FactorTheme


def test_theme_selector_default_cycle_excludes_macro_cross_asset():
    """MACRO_CROSS_ASSET must not be part of DEFAULT_THEME_CYCLE."""
    assert FactorTheme.MACRO_CROSS_ASSET not in ThemeSelector.DEFAULT_THEME_CYCLE
    assert len(ThemeSelector.DEFAULT_THEME_CYCLE) == 6


def test_opportunity_engine_does_not_generate_macro_cross_asset_opportunities():
    """Opportunity generator must only target viable catalog-supported themes."""
    engine = ResearchOpportunityEngine()
    cartography = FactorCartography()

    opps = engine.discover_and_rank(cartography=cartography, memory=None)
    themes = [opp.theme for opp in opps]
    assert FactorTheme.MACRO_CROSS_ASSET not in themes


def test_pure_llm_research_generator_handles_none_theme_cleanly():
    """When theme=None, prompt must not contain rigid Target Factor Theme constraint."""
    mock_client = MagicMock()
    catalog = default_catalog()
    settings = load_settings()
    gen = PureLLMResearchGenerator(client=mock_client, settings=settings, catalog=catalog)

    sys_prompt, usr_prompt = gen.build_research_prompt(theme=None)

    # Prompt must be open and data-driven without rigid theme boxing
    assert "Target Factor Theme:" not in usr_prompt
    assert "Available Catalog Categories:" in sys_prompt


def test_service_resolve_theme_cross_run_returns_none_for_pure_llm():
    """In pure_llm mode without explicit CLI theme, service returns None instead of forcing rotation."""
    settings = load_settings()
    service = AutonomousRunService(settings=settings)

    resolved = service._resolve_theme_cross_run(
        theme=None,
        iteration_id="iteration-1",
    )
    assert resolved is None
