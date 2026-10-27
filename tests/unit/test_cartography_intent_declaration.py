"""Intent declarations made by the cartographer must reach the final contract."""

from unittest.mock import MagicMock

from brain_research.agents.data_cartographer.agent import DataCartographerAgent
from brain_research.domain.alpha import default_catalog
from brain_research.llm_contracts.base import StepResult
from brain_research.llm_contracts.cartography.schemas import (
    DataCartographyConceptMapping,
    DataCartographyContract,
)

HYPOTHESIS = {
    "statement": "Price moves confirmed by trading activity persist",
    "target_concepts": ["closing price", "traded volume"],
    "required_intents": ["price_volume", "fundamental"],
}


def _contract(declared: dict[str, list[str]]) -> DataCartographyContract:
    return DataCartographyContract(
        mapped_concepts=[
            DataCartographyConceptMapping(
                concept_name="closing price",
                selected_fields=["close"],
                satisfies_intents=declared.get("close", []),
            ),
            DataCartographyConceptMapping(
                concept_name="traded volume",
                selected_fields=["cashflow_op"],
                satisfies_intents=declared.get("cashflow_op", []),
            ),
        ],
        final_selected_fields=["close", "cashflow_op"],
    )


def _client(first: DataCartographyContract, corrected: DataCartographyContract):
    client = MagicMock()
    client.chat_turn.return_value = StepResult(
        content=first.model_dump_json(),
        tool_calls=[],
        assistant_message={},
        finish_reason="stop",
    )
    client.complete_json.return_value = corrected
    return client


def _declared_intents(contract: DataCartographyContract) -> set[str]:
    return {i for m in contract.mapped_concepts for i in m.satisfies_intents}


def test_declared_intents_survive_contract_sanitization() -> None:
    first = _contract({"close": ["price_volume"], "cashflow_op": ["fundamental"]})
    client = _client(first, first)

    result = DataCartographerAgent(client, default_catalog()).explore_and_map(
        HYPOTHESIS
    )

    assert _declared_intents(result) >= set(HYPOTHESIS["required_intents"])
    by_concept = {
        m.concept_name: set(m.satisfies_intents) for m in result.mapped_concepts
    }
    assert by_concept == {
        "closing price": {"price_volume"},
        "traded volume": {"fundamental"},
    }
