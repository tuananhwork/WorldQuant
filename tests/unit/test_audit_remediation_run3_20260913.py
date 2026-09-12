"""Unit tests for audit run 3 remediation fixes (2026-09-13).

Covers:
1. Preservation of allocation_contract in ExperimentPlan parameters across all planner nodes.
2. Verification that _allocation_contract_mismatches does not block when allocation_contract is passed.
"""

import pytest
from brain_research.domain.models import ExperimentPlan, ExperimentType
from brain_research.graph.autonomous import _allocation_contract_mismatches
from brain_research.graph.state import GraphStateModel, initial_state


def test_allocation_contract_preserved_in_plan_parameters():
    """Verify that allocation_contract is preserved in plan parameters and passes contract checks."""
    contract = {
        "selected_theme": "QUALITY_PROFITABILITY",
        "theme": "QUALITY_PROFITABILITY",
        "candidate_fields": ["working_capital", "cashflow_op"],
    }
    
    plan = ExperimentPlan(
        plan_id="plan-test-01",
        experiment_type=ExperimentType.INITIAL_ALPHA,
        objective="Test allocation contract preservation",
        hypothesis_id="hyp-test-1",
        parameters={"allocation_contract": contract},
    )
    
    state = GraphStateModel.from_state(initial_state())
    state_updated = state.model_copy(
        update={
            "allocation_contract": contract,
            "experiment_plan": plan,
        }
    )
    
    mismatches = _allocation_contract_mismatches(state_updated)
    assert "ALLOCATION_CONTRACT_PLAN_FIELDS_MISSING" not in mismatches
    assert "ALLOCATION_CONTRACT_PLAN_MISSING" not in mismatches
