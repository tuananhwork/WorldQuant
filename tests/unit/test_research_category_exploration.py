"""The research prompt reports how much of each catalog category prior research explored.

Across 400 hypotheses the research LLM chose Fundamental/Analyst/Option/Price Volume and
never News (996 fields), Model or Social Media, while the prompt listed category names
only. Exploration counts come from the memory's explored field tokens, not a static list.
"""

from __future__ import annotations

from unittest.mock import MagicMock

from brain_research.application.research_synthesis import PureLLMResearchGenerator
from brain_research.config import Settings
from brain_research.domain.alpha import default_catalog
from brain_research.domain.alpha_default_catalog import BrainCatalog, CatalogField
from brain_research.domain.cartography import FactorCartography
from brain_research.domain.memory import ResearchMemory


def _catalog() -> BrainCatalog:
    fields = [
        CatalogField(name="sales", category="Fundamental"),
        CatalogField(name="assets", category="Fundamental"),
        CatalogField(name="news_tone", category="News"),
        CatalogField(name="news_buzz", category="News"),
        CatalogField(name="news_count", category="News"),
    ]
    return BrainCatalog(
        catalog_version="t", fields=fields, operators=default_catalog().operators
    )


def _system_prompt(memory: ResearchMemory | None) -> str:
    gen = PureLLMResearchGenerator(MagicMock(), Settings(), catalog=_catalog())
    system, _ = gen.build_research_prompt(memory=memory)
    return system


def test_prompt_counts_catalog_and_explored_fields_per_category() -> None:
    memory = ResearchMemory(
        cartography=FactorCartography(explored_field_tokens=["sales", "assets"])
    )

    system = _system_prompt(memory)

    assert "FUNDAMENTAL (2 / 2)" in system
    assert "NEWS (3 / 0)" in system


def test_prompt_without_memory_still_lists_category_sizes() -> None:
    system = _system_prompt(None)

    assert "FUNDAMENTAL (2 / 0)" in system
    assert "NEWS (3 / 0)" in system
