"""Tests verifying Cartographer schema strictness, reasoning extraction, and lexical stopword sanitation (ADR-207)."""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest
from pydantic import ValidationError

from brain_research.agents.data_cartographer.agent import DataCartographerAgent
from brain_research.agents.data_cartographer.tools import DataCartographerTools
from brain_research.domain.alpha import default_catalog
from brain_research.llm_contracts.cartography.schemas import (
    DataCartographyContract,
)


def test_data_cartography_contract_rejects_empty_fields_list() -> None:
    """Verify that DataCartographyContract rejects empty final_selected_fields and mapped_concepts."""
    with pytest.raises(ValidationError):
        DataCartographyContract(
            cartography_status="COMPLETED",
            reasoning_summary="Some selection",
            mapped_concepts=[],
            final_selected_fields=[],
        )


def test_sanitize_and_verify_contract_recovers_fields_from_reasoning_summary() -> None:
    """Verify that when final_selected_fields is omitted/empty, valid catalog fields are extracted from reasoning_summary."""
    catalog = default_catalog()
    agent = DataCartographerAgent(llm_client=MagicMock(), catalog=catalog)

    contract = DataCartographyContract.model_construct(
        cartography_status="COMPLETED",
        reasoning_summary="Selected high-coverage daily fields spanning implied_volatility_call_30, volume, and sales alongside subindustry.",
        mapped_concepts=[],
        final_selected_fields=[],
    )

    hypothesis = {
        "statement": "Price momentum with volatility skew.",
        "target_data_descriptions": ["30-day option implied volatility", "Daily trading volume"],
    }

    sanitized = agent._sanitize_and_verify_contract(contract, hypothesis)
    assert len(sanitized.final_selected_fields) >= 3
    assert "implied_volatility_call_30" in sanitized.final_selected_fields
    assert "volume" in sanitized.final_selected_fields


def test_search_fields_by_exact_terms_filters_out_common_stopwords_in_multiword_query() -> None:
    """Verify lexical search does not match unrelated fields like 'equity' when query has multiple words."""
    catalog = default_catalog()
    tools = DataCartographerTools(catalog)

    # In multiword queries, "equity" shouldn't hijack a price return concept to match balance sheet equity with 100 points
    query = "Trailing 5-day cumulative equity price return"
    matches = tools.search_fields_by_exact_terms(query, limit=5)
    match_names = [m["name"] for m in matches]

    # Should NOT return balance sheet equity as top match for price return
    if match_names:
        assert match_names[0] != "equity"
