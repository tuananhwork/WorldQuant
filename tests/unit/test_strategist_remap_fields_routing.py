"""Tests verifying Strategist REMAP_FIELDS decision and Graph routing (ADR-206)."""

from __future__ import annotations

from brain_research.domain.run_state import GraphState
from brain_research.graph.nodes.persistence_routes import _route_after_research_decision


def test_route_after_research_decision_remap_fields() -> None:
    """Verify that REMAP_FIELDS decision routes directly to data_cartographer_agent."""
    state: GraphState = {
        "run_id": "run-test-remap",
        "status": "RUNNING",
        "research_decision": "REMAP_FIELDS",
    }

    route = _route_after_research_decision(state)
    assert route == "data_cartographer_agent"
