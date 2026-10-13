"""Tests for DataCartographer field hallucination filtering (ADR-204)."""

from unittest.mock import MagicMock

from brain_research.agents.data_cartographer.agent import DataCartographerAgent
from brain_research.domain.alpha import BrainCatalog, CatalogField, CatalogOperator
from brain_research.llm_contracts.cartography.schemas import (
    DataCartographyConceptMapping,
    DataCartographyContract,
)


def test_cartographer_filters_out_hallucinated_fields() -> None:
    """Verify that DataCartographerAgent strictly filters out any fields that do not exist

    in the catalog, preventing uncataloged fields (e.g. actual_eps, eps_mean) from entering
    the authoritative contract.
    """
    valid_fields = ["anl4_afv4_eps_mean", "implied_volatility_put_30", "volume", "subindustry"]
    catalog = BrainCatalog(
        catalog_version="test-catalog",
        fields=[CatalogField(name=name, category="ANALYST", is_event=False) for name in valid_fields],
        operators=[CatalogOperator(name="rank", min_args=1, max_args=1)],
    )

    # Mock LLM client that returns hallucinated fields ('actual_eps', 'eps_mean')
    mock_llm = MagicMock()
    hallucinated_contract = DataCartographyContract(
        cartography_status="COMPLETED",
        reasoning_summary="Mapping with hallucinated fields",
        mapped_concepts=[
            DataCartographyConceptMapping(
                concept_name="Reported quarterly EPS",
                selected_fields=["actual_eps"],  # Hallucinated!
                rationale="Quarterly EPS",
            ),
            DataCartographyConceptMapping(
                concept_name="Options skew",
                selected_fields=["implied_volatility_put_30"],  # Valid
                rationale="Options metric",
            ),
        ],
        final_selected_fields=[
            "actual_eps",  # Hallucinated!
            "eps_mean",  # Hallucinated!
            "implied_volatility_put_30",  # Valid
            "volume",  # Valid
        ],
        suggested_grouping_field="subindustry",
    )
    mock_llm.complete_json.return_value = hallucinated_contract

    agent = DataCartographerAgent(llm_client=mock_llm, catalog=catalog)

    hypothesis = {
        "statement": "Firms with earnings surprise have option skew.",
        "target_data_descriptions": ["Reported quarterly EPS", "Options skew"],
    }

    result = agent.explore_and_map(hypothesis=hypothesis)

    # Crucial assertion: Hallucinated fields MUST NOT be present in final_selected_fields!
    assert "actual_eps" not in result.final_selected_fields
    assert "eps_mean" not in result.final_selected_fields
    assert "implied_volatility_put_30" in result.final_selected_fields
    assert "volume" in result.final_selected_fields
    # All fields must be in catalog
    catalog_set = set(catalog.field_names)
    for f in result.final_selected_fields:
        assert f in catalog_set
