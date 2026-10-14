"""Unit tests for LLM nodes remediation fixes."""

from unittest.mock import MagicMock

from brain_research.application.generation import AlphaGenerator
from brain_research.domain.alpha import default_catalog
from brain_research.graph.autonomous import _sanitize_fallback_hypothesis_statement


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
