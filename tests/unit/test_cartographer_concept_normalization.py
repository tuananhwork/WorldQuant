"""Unit tests for robust concept normalization in DataCartographerAgent."""

from unittest.mock import MagicMock

import pytest

from brain_research.agents.data_cartographer.agent import (
    CartographyMappingError,
    DataCartographerAgent,
)
from brain_research.domain.alpha import default_catalog
from brain_research.domain.models import (
    DataCartographyConceptMapping,
    DataCartographyContract,
)


def test_sanitize_and_verify_contract_tolerates_trailing_punctuation():
    """Verify that concepts with or without trailing periods match seamlessly."""
    catalog = default_catalog()
    agent = DataCartographerAgent(llm_client=MagicMock(), catalog=catalog)

    hypothesis = {
        "statement": "Inventory and sales divergence predicts returns.",
        # Hypothesis lists concepts WITH trailing period
        "target_atomic_concepts": [
            "Quarterly recognized top-line net sales from financial statements.",
            "Quarterly balance sheet inventory.",
        ],
    }

    # Contract lists concepts WITHOUT trailing period
    contract = DataCartographyContract(
        cartography_status="COMPLETED",
        mapped_concepts=[
            DataCartographyConceptMapping(
                concept_name="Quarterly recognized top-line net sales from financial statements",
                selected_fields=["sales"],
                rationale="direct measurement",
            ),
            DataCartographyConceptMapping(
                concept_name="Quarterly balance sheet inventory",
                selected_fields=["volume"],
                rationale="proxy measurement",
            ),
        ],
        final_selected_fields=["sales", "volume", "subindustry"],
        suggested_grouping_field="subindustry",
    )

    # Should not raise CartographyMappingError despite period difference!
    verified = agent._sanitize_and_verify_contract(contract, hypothesis)
    assert verified.cartography_status == "COMPLETED"


def test_explore_and_map_self_correction_tolerates_punctuation_and_field_replacements():
    """Verify that when first attempt has hallucinated field, self-correction with valid catalog fields succeeds."""
    catalog = default_catalog()
    # Mock LLM client that first returns invalid field via task, then corrects it
    mock_client = MagicMock()
    mock_client.chat_turn = MagicMock()

    # Initial mapping with hallucinated field 'deferred_revenue' (no trailing periods on concepts)
    initial_contract = DataCartographyContract(
        cartography_status="COMPLETED",
        mapped_concepts=[
            DataCartographyConceptMapping(
                concept_name="Quarterly balance sheet deferred revenue",
                selected_fields=["deferred_revenue"],  # Not in catalog!
                rationale="test",
            ),
            DataCartographyConceptMapping(
                concept_name="Quarterly net sales",
                selected_fields=["sales"],
                rationale="test",
            ),
        ],
        final_selected_fields=["deferred_revenue", "sales", "subindustry"],
        suggested_grouping_field="subindustry",
    )

    # Corrected contract with real catalog fields 'volume' (proxy in test catalog) and WITH trailing periods
    corrected_contract = DataCartographyContract(
        cartography_status="COMPLETED",
        mapped_concepts=[
            DataCartographyConceptMapping(
                concept_name="Quarterly balance sheet deferred revenue.",  # Trailing period!
                selected_fields=["volume"],  # Real catalog field
                rationale="test",
            ),
            DataCartographyConceptMapping(
                concept_name="Quarterly net sales.",  # Trailing period!
                selected_fields=["sales"],
                rationale="test",
            ),
        ],
        final_selected_fields=["volume", "sales", "subindustry"],
        suggested_grouping_field="subindustry",
    )

    agent = DataCartographerAgent(llm_client=mock_client, catalog=catalog)

    # Mock DataCartographyTask.execute to return initial_contract
    mock_task = MagicMock()
    mock_task.execute.return_value = initial_contract

    # Mock complete_json to return corrected_contract
    mock_client.complete_json.return_value = corrected_contract

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(
            "brain_research.agents.data_cartographer.agent.DataCartographyTask",
            lambda **kwargs: mock_task,
        )

        hypothesis = {
            "statement": "Deferred revenue predicts sales.",
            "target_atomic_concepts": [
                "Quarterly balance sheet deferred revenue.",
                "Quarterly net sales.",
            ],
        }

        contract = agent.explore_and_map(hypothesis=hypothesis)
        assert contract.cartography_status == "COMPLETED"
        assert "sales" in contract.final_selected_fields
        assert "volume" in contract.final_selected_fields


def test_cartography_self_correction_accepts_contract_assets_single_field_replacement():
    """Verify that unbilled contract assets concept can be corrected from 2 hallucinated fields to 1 real catalog field."""
    catalog = default_catalog()
    mock_client = MagicMock()
    mock_client.chat_turn = MagicMock()

    # Initial mapping with 2 hallucinated fields for contract assets
    initial_contract = DataCartographyContract(
        cartography_status="COMPLETED",
        mapped_concepts=[
            DataCartographyConceptMapping(
                concept_name="Quarterly balance sheet contract assets representing unbilled rights to consideration under ASC 606",
                selected_fields=[
                    "unbilled_receivables",
                    "receivables",
                ],  # Neither in catalog!
                rationale="test",
            ),
            DataCartographyConceptMapping(
                concept_name="Quarterly cash flow from operations from the statement of cash flows",
                selected_fields=["cash_flow_operating_activities"],  # Not in catalog!
                rationale="test",
            ),
        ],
        final_selected_fields=[
            "unbilled_receivables",
            "receivables",
            "cash_flow_operating_activities",
            "subindustry",
        ],
        suggested_grouping_field="subindustry",
    )

    # Corrected contract where contract assets is replaced by 1 real field 'volume' (present in test catalog)
    # and cash flow is replaced by 1 real field 'sales' (present in test catalog)
    corrected_contract = DataCartographyContract(
        cartography_status="COMPLETED",
        mapped_concepts=[
            DataCartographyConceptMapping(
                concept_name="Quarterly balance sheet contract assets representing unbilled rights to consideration under ASC 606",
                selected_fields=[
                    "volume"
                ],  # Real catalog field! (1 field replacing 2 hallucinated ones)
                rationale="test",
            ),
            DataCartographyConceptMapping(
                concept_name="Quarterly cash flow from operations from the statement of cash flows",
                selected_fields=["sales"],  # Real catalog field!
                rationale="test",
            ),
        ],
        final_selected_fields=["volume", "sales", "subindustry"],
        suggested_grouping_field="subindustry",
    )

    agent = DataCartographerAgent(llm_client=mock_client, catalog=catalog)

    mock_task = MagicMock()
    mock_task.execute.return_value = initial_contract
    mock_client.complete_json.return_value = corrected_contract

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(
            "brain_research.agents.data_cartographer.agent.DataCartographyTask",
            lambda **kwargs: mock_task,
        )

        hypothesis = {
            "statement": "Contract assets and cash flow predict returns.",
            "target_atomic_concepts": [
                "Quarterly balance sheet contract assets representing unbilled rights to consideration under ASC 606",
                "Quarterly cash flow from operations from the statement of cash flows",
            ],
        }

        contract = agent.explore_and_map(hypothesis=hypothesis)
        assert contract.cartography_status == "COMPLETED"
        assert "volume" in contract.final_selected_fields
        assert "sales" in contract.final_selected_fields


def test_missing_atomic_measurements_correction_accepts_exact_required_concept_name():
    """A paraphrased concept name is replaced by the exact required name on correction."""
    catalog = default_catalog()
    mock_client = MagicMock()
    mock_client.chat_turn = MagicMock()

    initial_contract = DataCartographyContract(
        cartography_status="COMPLETED",
        mapped_concepts=[
            DataCartographyConceptMapping(
                concept_name="Daily share volume and turnover stability",
                selected_fields=["volume"],
                rationale="test",
            ),
        ],
        final_selected_fields=["volume", "subindustry"],
        suggested_grouping_field="subindustry",
    )
    corrected_contract = DataCartographyContract(
        cartography_status="COMPLETED",
        mapped_concepts=[
            DataCartographyConceptMapping(
                concept_name="Daily share volume",
                selected_fields=["volume"],
                rationale="test",
            ),
        ],
        final_selected_fields=["volume", "subindustry"],
        suggested_grouping_field="subindustry",
    )
    agent = DataCartographerAgent(llm_client=mock_client, catalog=catalog)
    mock_task = MagicMock()
    mock_task.execute.return_value = initial_contract
    mock_client.complete_json.return_value = corrected_contract

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(
            "brain_research.agents.data_cartographer.agent.DataCartographyTask",
            lambda **kwargs: mock_task,
        )
        contract = agent.explore_and_map(
            hypothesis={
                "statement": "Volume stability predicts returns.",
                "target_atomic_concepts": ["Daily share volume"],
            }
        )
    assert contract.cartography_status == "COMPLETED"
    assert [m.concept_name for m in contract.mapped_concepts] == ["Daily share volume"]


def test_sanitize_and_verify_contract_enforces_concept_coverage_from_target_concepts_fallback():
    """_sanitize_and_verify_contract must check target_concepts when target_atomic_concepts is absent."""
    catalog = default_catalog()
    mock_client = MagicMock()
    agent = DataCartographerAgent(llm_client=mock_client, catalog=catalog)

    contract = DataCartographyContract(
        cartography_status="COMPLETED",
        mapped_concepts=[
            DataCartographyConceptMapping(
                concept_name="Trading Volume",
                selected_fields=["volume"],
                rationale="test",
            ),
        ],
        final_selected_fields=["volume", "subindustry"],
        suggested_grouping_field="subindustry",
    )
    # Hypothesis has target_concepts, NOT target_atomic_concepts
    hypothesis = {
        "statement": "Volume and sales predict returns.",
        "target_concepts": ["Trading Volume", "Net Sales"],
    }
    with pytest.raises(CartographyMappingError) as exc_info:
        agent._sanitize_and_verify_contract(contract, hypothesis)
    assert exc_info.value.diagnostic.reason == "MISSING_ATOMIC_MEASUREMENTS"
    assert "Net Sales" in exc_info.value.diagnostic.concepts
