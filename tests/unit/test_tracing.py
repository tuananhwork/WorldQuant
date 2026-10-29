"""Unit tests for Langfuse observability tracing."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest

from brain_research.application.tracing import traced_graph_node
from brain_research.application.tracing_core import LangfuseTracer
from brain_research.config import Settings
from brain_research.domain.run_state import GraphState, initial_state
from tests.unit.otel_doubles import active_otel_span


def test_tracer_disabled_by_default() -> None:
    LangfuseTracer.reset()
    settings = Settings(langfuse_enabled=False)
    client = LangfuseTracer.get_client(settings)
    assert client is None

    with LangfuseTracer.trace_run("run-1") as obs:
        assert obs is None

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


def test_traced_graph_node_records_error_on_exception() -> None:
    mock_obs = MagicMock()
    mock_client = MagicMock()
    mock_client.get_current_trace_id.return_value = "trace-err"
    obs_enter = mock_client.start_as_current_observation.return_value.__enter__
    obs_enter.return_value = mock_obs

    @traced_graph_node("failing_node", as_type="agent")
    def failing_node(state: GraphState) -> GraphState:
        raise ValueError("simulated node failure")

    with (
        patch.object(LangfuseTracer, "get_client", return_value=mock_client),
        active_otel_span(),
    ):
        with pytest.raises(ValueError, match="simulated node failure"):
            failing_node({"status": "RUNNING", "iteration_id": "iter-1"})

    mock_obs.update.assert_called_once_with(
        level="ERROR",
        status_message="simulated node failure",
        output={"error": "simulated node failure", "status": "ERROR"},
    )


def test_trace_node_requires_active_trace_by_default() -> None:
    LangfuseTracer.reset()
    mock_client = MagicMock()
    mock_client.get_current_trace_id.return_value = None

    with patch.object(LangfuseTracer, "get_client", return_value=mock_client):
        with LangfuseTracer.trace_node("standalone_node", as_type="span") as obs:
            assert obs is None
        mock_client.start_as_current_observation.assert_not_called()


def test_trace_node_accepts_explicit_propagated_context() -> None:
    LangfuseTracer.reset()
    mock_client = MagicMock()
    mock_client.get_current_trace_id.return_value = None
    mock_obs = MagicMock()
    obs_enter = mock_client.start_as_current_observation.return_value.__enter__
    obs_enter.return_value = mock_obs
    trace_context = {"trace_id": "trace-explicit", "parent_span_id": "span-root"}

    with patch.object(LangfuseTracer, "get_client", return_value=mock_client):
        with LangfuseTracer.trace_node(
            "propagated_node",
            trace_context=trace_context,
        ) as obs:
            assert obs is mock_obs

    assert (
        mock_client.start_as_current_observation.call_args.kwargs["trace_context"]
        == trace_context
    )


def test_trace_node_executes_when_trace_is_active() -> None:
    LangfuseTracer.reset()
    mock_client = MagicMock()
    mock_client.get_current_trace_id.return_value = "active-trace-1"
    mock_obs = MagicMock()
    obs_enter = mock_client.start_as_current_observation.return_value.__enter__
    obs_enter.return_value = mock_obs

    with (
        patch.object(LangfuseTracer, "get_client", return_value=mock_client),
        active_otel_span(),
    ):
        with LangfuseTracer.trace_node("active_node", as_type="span") as obs:
            assert obs is mock_obs
        mock_client.start_as_current_observation.assert_called_once()


def test_traced_graph_node_summarizes_merged_delta_state() -> None:
    mock_client = MagicMock()
    mock_client.get_current_trace_id.return_value = "trace-node"
    mock_obs = MagicMock()
    mock_client.start_as_current_observation.return_value.__enter__.return_value = (
        mock_obs
    )

    @traced_graph_node("browser_simulate")
    def browser_simulate(state: GraphState) -> GraphState:
        return {
            "simulation": {
                "status": "SUCCEEDED",
                "external_id": "sim-1",
                "metrics": {"fitness": 1.25, "sharpe": 1.4},
            }
        }

    with (
        patch.object(LangfuseTracer, "get_client", return_value=mock_client),
        active_otel_span(),
    ):
        browser_simulate(initial_state())

    output_calls = [
        call.kwargs["output"]
        for call in mock_obs.update.call_args_list
        if "output" in call.kwargs
    ]
    assert output_calls
    output = output_calls[-1]
    assert output["status"] == "RUNNING"
    assert output["simulation_status"] == "SUCCEEDED"
    assert output["external_id"] == "sim-1"
    assert output["metrics"] == {"fitness": 1.25, "sharpe": 1.4}
    assert output["metrics_summary"]["fitness"] == 1.25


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


def test_trace_run_makes_each_iteration_its_own_trace_in_the_base_run_session() -> None:
    LangfuseTracer.reset()
    mock_client = MagicMock()
    mock_client.get_current_trace_id.return_value = None
    iter_obs = MagicMock()
    iter_obs.trace_id = "trace-iter-1"
    mock_client.start_as_current_observation.return_value.__enter__.return_value = (
        iter_obs
    )

    with (
        patch("langfuse.propagate_attributes") as mock_prop,
        patch.object(LangfuseTracer, "get_client", return_value=mock_client),
    ):
        with LangfuseTracer.trace_run("run-100-lane2", metadata={"key": "val"}):
            # The run scope opens no long-lived observation of its own.
            mock_client.start_as_current_observation.assert_not_called()
            with LangfuseTracer.trace_iteration("run-100-lane2", "iter-1") as i_obs:
                assert i_obs is iter_obs

    iteration_prop = mock_prop.call_args_list[0].kwargs
    assert iteration_prop["trace_name"] == "worldquant.iteration"
    assert iteration_prop["session_id"] == "run-100"
    assert "lane:2" in iteration_prop["tags"]
    assert iteration_prop["metadata"]["iteration_id"] == "iter-1"
    assert all(isinstance(v, str) for v in iteration_prop["metadata"].values())

    first_obs = mock_client.start_as_current_observation.call_args_list[0].kwargs
    assert first_obs["name"] == "iteration"
    assert first_obs["trace_context"] is None


def test_extract_node_output_summary_has_no_null_status() -> None:
    from brain_research.application.tracing import _extract_node_output_summary

    # Node returning delta state without status key
    delta_result: GraphState = {
        "candidate": {
            "candidate_id": "c-1",
            "expression": "rank(close)",
            "status": "DUPLICATE",
        }
    }
    summary = _extract_node_output_summary("dedupe", delta_result)
    assert summary.get("status") is not None
    assert summary.get("status") in ("COMPLETED", "DUPLICATE")
    assert summary.get("is_duplicate") is True


def test_trace_run_publishes_run_summary_trace_on_exit() -> None:
    LangfuseTracer.reset()
    mock_client = MagicMock()
    summary_obs = MagicMock()
    mock_client.start_as_current_observation.return_value.__enter__.return_value = (
        summary_obs
    )

    with (
        patch("langfuse.propagate_attributes") as mock_prop,
        patch.object(LangfuseTracer, "get_client", return_value=mock_client),
    ):
        with LangfuseTracer.trace_run("run-audit-meta") as scope:
            assert scope is not None
            scope.update(output={"summary": "COMPLETED | 3 exp"})

        kwargs = mock_prop.call_args.kwargs
        assert kwargs["trace_name"] == "worldquant.run_summary"
        assert kwargs["session_id"] == "run-audit-meta"
        assert kwargs["user_id"] is not None
        assert kwargs["metadata"]["release"] is not None
        assert kwargs["version"] is not None

        obs_kwargs = mock_client.start_as_current_observation.call_args.kwargs
        assert obs_kwargs["name"] == "run.summary"
        output = summary_obs.update.call_args.kwargs["output"]
        assert output == {"run_id": "run-audit-meta", "summary": "COMPLETED | 3 exp"}
