"""Tests for typed_node transition wrapper (ADR-210, codebase-design)."""

from __future__ import annotations

from brain_research.domain.run_state import GraphState, GraphStateModel
from brain_research.graph.nodes.common import typed_node


def test_typed_node_handles_dict_updates():
    @typed_node
    def sample_node(model: GraphStateModel) -> dict:
        assert isinstance(model, GraphStateModel)
        return {"run_id": "updated-run-123"}

    raw_state: GraphState = {"run_id": "initial-run"}  # type: ignore[typeddict-item]
    result = sample_node(raw_state)
    assert result["run_id"] == "updated-run-123"


def test_typed_node_handles_model_returns():
    @typed_node
    def sample_model_node(model: GraphStateModel) -> GraphStateModel:
        return model.model_copy(update={"run_id": "model-copied-run"})

    raw_state: GraphState = {"run_id": "initial-run"}  # type: ignore[typeddict-item]
    result = sample_model_node(raw_state)
    assert result["run_id"] == "model-copied-run"
