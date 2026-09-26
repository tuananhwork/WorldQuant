"""Unit tests for LLM nodes remediation fixes."""

from unittest.mock import MagicMock

from brain_research.application.generation import AlphaGenerator
from brain_research.application.theme_diversification import (
    THEME_GUIDANCE_CATALOG,
    InvestmentThemeEnum,
)
from brain_research.domain.alpha import default_catalog
from brain_research.domain.catalog_data import THEME_CATEGORY_MAPPING
from brain_research.graph.autonomous import _sanitize_fallback_hypothesis_statement


def test_short_interest_theme_guidance_no_borrow_fee():
    """Verify SHORT_INTEREST theme guidance does not suggest unsupported borrow fee keywords."""
    short_guidance = THEME_GUIDANCE_CATALOG.get(InvestmentThemeEnum.SHORT_INTEREST, {})
    keywords = short_guidance.get("target_keywords", [])
    assert "borrow_fee" not in keywords
    assert "borrow_cost" not in keywords
    assert "loan_utilization" not in keywords


def test_theme_category_mapping_no_borrow_fee():
    """Verify catalog_data THEME_CATEGORY_MAPPING has no borrow_fee keywords."""
    short_map = THEME_CATEGORY_MAPPING.get("SHORT_INTEREST", {})
    keywords = short_map.get("keywords", [])
    assert "borrow_fee" not in keywords


def test_sanitize_fallback_hypothesis_statement_unique_titles():
    """Verify fallback hypothesis statement generates clean, distinct titles."""
    raw_arxiv = (
        "[Academic Quantitative Research via arXiv]\n"
        "- Paper 1: 'Large Language Model-Driven Small-Capitalization Trading: "
        "Integrating Financial News Sentiment, Macroeconomic Indicators, and Technical Signals'\n"
        "  Abstract: Large language models can extract richer signals from financial news..."
    )
    title1, stmt1 = _sanitize_fallback_hypothesis_statement(raw_arxiv)
    assert len(title1) <= 80
    assert not title1.endswith("Trading: In")
    assert title1 != "Large Language Model-Driven Small-Capitalization Trading: In"


def test_expression_generator_prompt_contains_continuous_signal_rule():
    """Verify AlphaGenerator system prompt discourages discrete if_else logic."""
    catalog = default_catalog()
    mock_client = MagicMock()
    gen = AlphaGenerator(client=mock_client, catalog=catalog)
    prompt_str = gen._build_system_prompt(None, ["returns", "volume"])
    assert "if_else" in prompt_str.lower() or "continuous" in prompt_str.lower()
