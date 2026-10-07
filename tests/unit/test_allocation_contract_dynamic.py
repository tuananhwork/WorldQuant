"""Tests for Phase 4: Dynamic AllocationContract — no hardcoded keywords.

These tests verify that:
  - _materialize_allocation_contract() supports target_datasets field
  - When dataset IDs are present, they are preserved in the contract
  - AllocationContract no longer relies on static template keywords as its primary source

Red-Green-Refactor pattern.
"""

from brain_research.graph.nodes.hypothesis_contract import (
    _materialize_allocation_contract,
)


def test_materialize_contract_supports_target_datasets():
    """_materialize_allocation_contract() must preserve 'target_datasets' when present."""
    allocation = {
        "allocation_id": "alloc-test-1",
        "selected_theme": "ANALYST_SENTIMENT",
        "objective": "Test allocation",
        "metadata": {
            "target_categories": ["analyst"],
            "target_keywords": ["analyst4", "news18"],
            "candidate_fields": [],
            "target_datasets": ["analyst4", "news18"],
        },
    }
    contract = _materialize_allocation_contract(allocation)
    assert "target_datasets" in contract, (
        "_materialize_allocation_contract() must include 'target_datasets' in the output "
        "when present in allocation metadata."
    )
    assert contract["target_datasets"] == ["analyst4", "news18"], (
        "target_datasets must be preserved exactly as provided."
    )


def test_materialize_contract_basic_fields_preserved():
    """_materialize_allocation_contract() must preserve basic contract fields."""
    allocation = {
        "allocation_id": "alloc-test-2",
        "selected_theme": "FUNDAMENTAL_VALUATION",
        "objective": "Test fundamental allocation",
        "metadata": {
            "target_categories": ["fundamental"],
            "target_keywords": ["fundamental6"],
            "candidate_fields": ["sales", "assets"],
        },
    }
    contract = _materialize_allocation_contract(allocation)
    assert "allocation_id" in contract
    assert "selected_theme" in contract or "target_categories" in contract
    assert isinstance(contract.get("target_categories", []), list)


def test_materialize_contract_with_dataset_capabilities_brief():
    """_materialize_allocation_contract() must include dataset_capabilities_brief when provided."""
    allocation = {
        "allocation_id": "alloc-test-3",
        "selected_theme": "VOLATILITY_RISK",
        "objective": "Volatility allocation",
        "metadata": {
            "target_categories": ["option"],
            "target_keywords": ["option8"],
            "candidate_fields": [],
            "target_datasets": ["option8", "pv1"],
            "dataset_capabilities_brief": "Volatility Data — 64 fields | Price Volume Data — 21 fields",
        },
    }
    contract = _materialize_allocation_contract(allocation)
    assert "dataset_capabilities_brief" in contract, (
        "_materialize_allocation_contract() must preserve 'dataset_capabilities_brief' "
        "from allocation metadata when provided."
    )
    assert "Volatility" in contract["dataset_capabilities_brief"], (
        "dataset_capabilities_brief content must be preserved."
    )
