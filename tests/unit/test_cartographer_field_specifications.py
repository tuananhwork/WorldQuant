"""Catalog metadata must not be replaced by guesses based on field names."""

from unittest.mock import MagicMock

from brain_research.agents.data_cartographer.agent import DataCartographerAgent
from brain_research.domain.alpha import default_catalog
from brain_research.domain.alpha_default_catalog import CatalogField
from brain_research.llm_contracts.base import StepResult
from brain_research.llm_contracts.cartography.schemas import DataCartographyContract


def test_cartographer_preserves_verified_metadata_and_unknowns() -> None:
    catalog = default_catalog().model_copy(
        update={
            "fields": [
                CatalogField(
                    name="anl4_metric",
                    category="analyst",
                    unit="RATIO",
                    update_frequency="DAILY",
                ),
                CatalogField(name="sales", category="fundamental"),
            ]
        }
    )
    contract = DataCartographyContract(
        mapped_concepts=[
            {
                "concept_name": "measurements",
                "selected_fields": ["anl4_metric", "sales"],
            }
        ],
        final_selected_fields=["anl4_metric", "sales"],
    )
    client = MagicMock()
    client.chat_turn.return_value = StepResult(
        content=contract.model_dump_json(),
        tool_calls=[],
        assistant_message={},
        finish_reason="stop",
    )
    result = DataCartographerAgent(client, catalog).explore_and_map(
        {"statement": "Measurements"}
    )
    assert result.field_specifications["anl4_metric"].cadence == "DAILY"
    assert result.field_specifications["anl4_metric"].unit == "RATIO"
    assert result.field_specifications["sales"].cadence == "UNKNOWN"
    assert result.field_specifications["sales"].unit == "UNKNOWN"
    assert result.field_specifications["sales"].subuniverse_suitability == "UNKNOWN"
