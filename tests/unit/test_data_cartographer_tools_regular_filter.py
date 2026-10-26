"""Unit tests verifying DataCartographerTools strictly filters out event-only datafields for regular alphas (ADR-213).

Verifies:
1. search_fields_by_exact_terms filters is_event=True fields by default.
2. search_fields_by_exact_terms enriches returned dicts with is_event_field and is_regular_compatible flags.
3. find_fields_by_semantic_concept hybrid fallback preserves filter_regular=True.
4. explore_dataset_catalog filters is_event=True fields by default.
"""

from __future__ import annotations

from unittest.mock import patch

from brain_research.agents.data_cartographer.tools import DataCartographerTools
from brain_research.domain.alpha_default_catalog import (
    BrainCatalog,
    CatalogField,
    CatalogOperator,
)


def _build_test_catalog_with_event_and_regular_fields() -> BrainCatalog:
    """Build mock catalog containing both regular matrix fields and event-only fields."""
    return BrainCatalog(
        catalog_version="v_test_event_filter",
        fields=[
            CatalogField(
                name="volume",
                category="Price Volume",
                data_type="matrix",
                dataset_id="pv1",
                coverage=1.0,
                is_event=False,
                description="Daily trading volume of common shares",
            ),
            CatalogField(
                name="vwap",
                category="Price Volume",
                data_type="matrix",
                dataset_id="pv1",
                coverage=1.0,
                is_event=False,
                description="Volume weighted average price",
            ),
            CatalogField(
                name="equity_sentiment_score",
                category="News",
                data_type="vector",
                dataset_id="news1",
                coverage=0.90,
                is_event=True,
                description="Daily firm-level qualitative news sentiment score",
            ),
            CatalogField(
                name="composite_sentiment_score_2",
                category="News",
                data_type="vector",
                dataset_id="news1",
                coverage=0.88,
                is_event=True,
                description="Aggregated composite news sentiment score 2",
            ),
            CatalogField(
                name="anl4_eps_mean",
                category="Analyst",
                data_type="matrix",
                dataset_id="analyst4",
                coverage=0.98,
                is_event=False,
                description="Consensus mean analyst earnings per share estimate",
            ),
        ],
        operators=[
            CatalogOperator(
                name="rank",
                category="Cross Sectional",
                min_args=1,
                max_args=1,
                signature="rank(x)",
            )
        ],
    )


def test_search_fields_by_exact_terms_filters_event_fields_by_default() -> None:
    """[GUARD:EVENT_FIELD_LEAKAGE] search_fields_by_exact_terms must exclude event-only fields when filter_regular=True."""
    catalog = _build_test_catalog_with_event_and_regular_fields()
    tools = DataCartographerTools(catalog)

    # Search for 'sentiment score' which matches both equity_sentiment_score and composite_sentiment_score_2
    results = tools.search_fields_by_exact_terms(terms="sentiment score")
    # Both sentiment fields have is_event=True, so default filter_regular=True must return empty
    assert len(results) == 0

    # When explicitly allowing non-regular/event fields (filter_regular=False)
    unfiltered = tools.search_fields_by_exact_terms(
        terms="sentiment score", filter_regular=False
    )
    assert len(unfiltered) >= 1
    unfiltered_names = [f["name"] for f in unfiltered]
    assert "equity_sentiment_score" in unfiltered_names


def test_search_fields_by_exact_terms_enriches_regular_compatible_flags() -> None:
    """search_fields_by_exact_terms must return is_event_field and is_regular_compatible in dict payload."""
    catalog = _build_test_catalog_with_event_and_regular_fields()
    tools = DataCartographerTools(catalog)

    results = tools.search_fields_by_exact_terms(terms="volume vwap")
    assert len(results) >= 2
    for item in results:
        assert "is_event_field" in item
        assert "is_regular_compatible" in item
        assert item["is_event_field"] is False
        assert item["is_regular_compatible"] is True


def test_explore_dataset_catalog_filters_event_fields_by_default() -> None:
    """explore_dataset_catalog must filter event-only fields when filter_regular=True."""
    catalog = _build_test_catalog_with_event_and_regular_fields()
    tools = DataCartographerTools(catalog)

    # news1 dataset contains only event fields
    regular_results = tools.explore_dataset_catalog(
        dataset_id="news1", filter_regular=True
    )
    assert len(regular_results) == 0

    # When filter_regular=False, should return the event fields
    all_results = tools.explore_dataset_catalog(
        dataset_id="news1", filter_regular=False
    )
    assert len(all_results) >= 1
    assert all_results[0]["name"] in [
        "equity_sentiment_score",
        "composite_sentiment_score_2",
    ]
    assert all_results[0]["is_event_field"] is True
    assert all_results[0]["is_regular_compatible"] is False


def test_find_fields_by_semantic_concept_hybrid_preserves_regular_filter() -> None:
    """find_fields_by_semantic_concept hybrid search must not leak event fields through lexical fallback."""
    catalog = _build_test_catalog_with_event_and_regular_fields()
    tools = DataCartographerTools(catalog)

    # Mock vector search to return empty so hybrid lexical search kicks in
    with patch(
        "brain_research.adapters.vector_store.search_vector_datafields", return_value=[]
    ):
        results = tools.find_fields_by_semantic_concept(
            "qualitative news sentiment score"
        )
        # Lexical search must NOT return event fields
        matched_names = [r["name"] for r in results]
        assert "equity_sentiment_score" not in matched_names
        assert "composite_sentiment_score_2" not in matched_names
