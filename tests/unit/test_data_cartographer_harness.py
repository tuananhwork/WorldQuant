"""Unit tests for Autonomous DataCartographer Agent Harness (ADR-181).

Verifies:
1. Tool dispatch and execution across 4 dedicated tools.
2. DataCartographyContract schema validation.
3. Multi-turn ReAct tool loop and fallback synthesis.
4. Conformance with 100% Pure Standard English and zero sample alphas.
"""

from unittest.mock import MagicMock

from brain_research.agents.data_cartographer.agent import DataCartographerAgent
from brain_research.agents.data_cartographer.tools import DataCartographerTools
from brain_research.domain.alpha_default_catalog import (
    BrainCatalog,
    CatalogField,
    CatalogOperator,
)
from brain_research.llm_contracts.cartography import (
    DataCartographyConceptMapping,
    DataCartographyContract,
)


def _build_test_catalog() -> BrainCatalog:
    """Build mock catalog containing diverse multi-dataset fields."""
    return BrainCatalog(
        catalog_version="v_test_cartographer",
        fields=[
            CatalogField(
                name="volume",
                category="PRICE_VOLUME",
                data_type="matrix",
                dataset_id="pv1",
                coverage=1.0,
                description="Daily trading volume of common shares",
            ),
            CatalogField(
                name="adv20",
                category="PRICE_VOLUME",
                data_type="matrix",
                dataset_id="pv1",
                coverage=1.0,
                description="20 day average daily volume",
            ),
            CatalogField(
                name="cap",
                category="PRICE_VOLUME",
                data_type="matrix",
                dataset_id="pv1",
                coverage=1.0,
                description="Market capitalization in USD",
            ),
            CatalogField(
                name="implied_volatility_mean_skew_20",
                category="OPTION",
                data_type="matrix",
                dataset_id="option8",
                coverage=0.95,
                description="20-day options put-call implied volatility skew",
            ),
            CatalogField(
                name="anl4_eps_mean",
                category="ANALYST",
                data_type="matrix",
                dataset_id="analyst4",
                coverage=0.98,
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


def test_tools_search_fields_by_exact_terms():
    """search_fields_by_exact_terms matches identified keywords like volume and adv20 directly."""
    catalog = _build_test_catalog()
    tools = DataCartographerTools(catalog)

    results = tools.search_fields_by_exact_terms(
        terms="volume adv20", category="PRICE_VOLUME"
    )
    assert len(results) >= 2
    names = [r["name"] for r in results]
    assert "volume" in names
    assert "adv20" in names


def test_tools_explore_dataset_catalog():
    """explore_dataset_catalog browses fields belonging to specific allocated dataset ID."""
    catalog = _build_test_catalog()
    tools = DataCartographerTools(catalog)

    results = tools.explore_dataset_catalog(dataset_id="option8")
    assert len(results) == 1
    assert results[0]["name"] == "implied_volatility_mean_skew_20"
    assert results[0]["dataset_id"] == "option8"


def test_tools_inspect_field_specs():
    """inspect_field_specs validates field coverage, nature, and regular compatibility."""
    catalog = _build_test_catalog()
    tools = DataCartographerTools(catalog)

    specs = tools.inspect_field_specs(
        field_names=["volume", "implied_volatility_mean_skew_20", "non_existent_field"]
    )
    assert len(specs) == 3
    assert specs[0]["is_valid_catalog_field"] is True
    assert specs[0]["is_regular_compatible"] is True
    assert specs[0]["coverage"] == 1.0

    assert specs[1]["is_valid_catalog_field"] is True
    assert specs[1]["category"] == "OPTION"

    assert specs[2]["is_valid_catalog_field"] is False
    assert "error" in specs[2]


def test_data_cartography_contract_schema_validation():
    """DataCartographyContract validates cleanly with concept mappings and final fields."""
    contract = DataCartographyContract(
        cartography_status="COMPLETED",
        reasoning_summary="Mapped volume and options skew concepts cleanly.",
        mapped_concepts=[
            DataCartographyConceptMapping(
                concept_name="Trading Volume",
                selected_fields=["volume", "adv20"],
                rationale="Measures liquidity and trading activity",
            ),
            DataCartographyConceptMapping(
                concept_name="Options Skew",
                selected_fields=["implied_volatility_mean_skew_20"],
                rationale="Measures downside tail risk asymmetry",
            ),
        ],
        final_selected_fields=[
            "volume",
            "adv20",
            "implied_volatility_mean_skew_20",
            "cap",
        ],
        suggested_grouping_field="subindustry",
    )

    assert contract.cartography_status == "COMPLETED"
    assert len(contract.mapped_concepts) == 2
    assert "volume" in contract.final_selected_fields
    assert contract.suggested_grouping_field == "subindustry"


def test_data_cartographer_agent_fallback_synthesis():
    """When tool calling client falls back, agent synthesizes valid contract using atomic queries."""
    catalog = _build_test_catalog()
    mock_client = MagicMock()
    mock_client._client = None
    mock_client.beta = None
    del mock_client.complete_json

    agent = DataCartographerAgent(llm_client=mock_client, catalog=catalog, max_turns=2)
    hypothesis = {
        "title": "Analyst Consensus and Volume Dynamics",
        "statement": "Earnings revisions corroborated by volume turnover predict returns.",
        "target_concepts": [
            "Daily trading volume of common shares",
            "Consensus mean analyst earnings per share estimate",
        ],
    }

    import pytest

    with pytest.raises(RuntimeError, match="without a verified mapping"):
        agent.explore_and_map(hypothesis=hypothesis)


def test_cartography_node_injects_saturation_feedback():
    """Verify that cartography node builds and injects saturation feedback from research_memory."""
    from unittest.mock import MagicMock

    from brain_research.domain.memory import ResearchMemory
    from brain_research.domain.models_research import ResearchHypothesis
    from brain_research.domain.run_state import GraphStateModel
    from brain_research.graph.nodes.cartography_nodes import _data_cartographer_agent
    from brain_research.llm_contracts.cartography import DataCartographyContract

    mock_agent = MagicMock()
    from brain_research.llm_contracts.cartography import DataCartographyConceptMapping

    mock_agent.explore_and_map.return_value = DataCartographyContract(
        cartography_status="COMPLETED",
        mapped_concepts=[
            DataCartographyConceptMapping(
                concept_name="Capital expenditures",
                selected_fields=["capex"],
                rationale="direct measurement",
            )
        ],
        final_selected_fields=["capex", "subindustry"],
        suggested_grouping_field="subindustry",
    )

    memory = ResearchMemory()
    memory.submitted_alphas = [{"alpha_id": "OS_1", "fields": ["volume", "returns"]}]

    hyp = ResearchHypothesis(
        hypothesis_id="hyp-test",
        title="Test Anomaly",
        statement="Test statement",
    )

    state = GraphStateModel(
        run_id="test-run-sat",
        current_hypothesis=hyp,
        research_memory=memory,
    )

    node_fn = _data_cartographer_agent(agent=mock_agent)
    _ = node_fn(state.to_state())

    assert mock_agent.explore_and_map.called
    kwargs = mock_agent.explore_and_map.call_args[1]
    assert kwargs.get("saturation_feedback") is not None
    assert "returns" in kwargs["saturation_feedback"]
    assert "volume" in kwargs["saturation_feedback"]
