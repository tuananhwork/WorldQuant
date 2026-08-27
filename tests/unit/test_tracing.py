"""Unit tests for Langfuse observability tracing."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

from brain_research.application.tracing import LangfuseTracer, traced_graph_node
from brain_research.config import Settings
from brain_research.graph.state import GraphState


def test_tracer_disabled_by_default() -> None:
    LangfuseTracer.reset()
    settings = Settings(langfuse_enabled=False)
    client = LangfuseTracer.get_client(settings)
    assert client is None

    with LangfuseTracer.trace_iteration("run-1", "iter-1") as obs:
        assert obs is None

    with LangfuseTracer.trace_node("test_node") as obs:
        assert obs is None

    with LangfuseTracer.trace_generation("test_gen", "model", []) as obs:
        assert obs is None


def test_traced_graph_node_decorator_passthrough() -> None:
    @traced_graph_node("test_node", as_type="span")
    def sample_node(state: GraphState) -> GraphState:
        return {**state, "status": "COMPLETED"}

    input_state: GraphState = {"status": "RUNNING", "iteration_id": "iter-1"}
    output = sample_node(input_state)
    assert output["status"] == "COMPLETED"


def test_tracer_records_scores_when_available() -> None:
    LangfuseTracer.reset()
    mock_client = MagicMock()
    mock_client.get_current_trace_id.return_value = "trace-123"

    with patch.object(LangfuseTracer, "get_client", return_value=mock_client):
        LangfuseTracer.record_score("sharpe_ratio", 1.5, data_type="NUMERIC")
        mock_client.create_score.assert_called_once_with(
            trace_id="trace-123",
            name="sharpe_ratio",
            value=1.5,
            data_type="NUMERIC",
            metadata=None,
        )
