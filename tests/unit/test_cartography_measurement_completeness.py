"""Mandatory measurements survive reduced high-level intent mappings."""

from unittest.mock import MagicMock

import pytest

from brain_research.agents.data_cartographer.agent import DataCartographerAgent
from brain_research.domain.alpha import default_catalog
from brain_research.llm_contracts.base import StepResult
from brain_research.llm_contracts.cartography.schemas import DataCartographyContract


def test_mapping_cannot_omit_requested_atomic_measurement() -> None:
    incomplete = DataCartographyContract(
        mapped_concepts=[{"concept_name": "price", "selected_fields": ["close"]}],
        final_selected_fields=["close"],
    )
    client = MagicMock()
    client.chat_turn.return_value = StepResult(
        content=incomplete.model_dump_json(), tool_calls=[], assistant_message={}, finish_reason="stop",
    )
    client.complete_json.return_value = incomplete
    with pytest.raises(RuntimeError):
        DataCartographerAgent(client, default_catalog()).explore_and_map({
            "statement": "Price conditioned on trading volume",
            "target_atomic_concepts": ["price", "trading volume"],
        })


def test_mapping_accepts_complete_requested_measurement() -> None:
    complete = DataCartographyContract(
        mapped_concepts=[{"concept_name": "price", "selected_fields": ["close"]}],
        final_selected_fields=["close"],
    )
    client = MagicMock()
    client.chat_turn.return_value = StepResult(
        content=complete.model_dump_json(), tool_calls=[], assistant_message={}, finish_reason="stop",
    )
    result = DataCartographerAgent(client, default_catalog()).explore_and_map({
        "statement": "Price persistence", "target_atomic_concepts": ["price"],
    })
    assert result.final_selected_fields == ["close"]
