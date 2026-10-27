"""Unit tests for Langfuse observability tracing."""

from __future__ import annotations

from typing import get_type_hints
from unittest.mock import MagicMock, patch

import pytest

from brain_research.application.tracing import traced_graph_node, traced_graph_route
from brain_research.application.tracing_core import LangfuseTracer
from brain_research.config import Settings
from brain_research.domain.run_state import GraphState, initial_state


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

    with patch.object(LangfuseTracer, "get_client", return_value=mock_client):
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

    with patch.object(LangfuseTracer, "get_client", return_value=mock_client):
        with LangfuseTracer.trace_node("active_node", as_type="span") as obs:
            assert obs is mock_obs
        mock_client.start_as_current_observation.assert_called_once()


def test_traced_graph_route_records_decision_under_explicit_context() -> None:
    mock_client = MagicMock()
    mock_client.get_current_trace_id.return_value = None
    mock_obs = MagicMock()
    mock_client.start_as_current_observation.return_value.__enter__.return_value = (
        mock_obs
    )
    trace_context = {"trace_id": "trace-route", "parent_span_id": "span-iteration"}

    route = traced_graph_route("after_evaluation", lambda state: "analyze")
    state: GraphState = {
        "status": "RUNNING",
        "current_node": "evaluate",
        "trace_context": trace_context,
        "audit_events": [{"event_type": "evaluation_completed", "payload": {}}],
    }

    with patch.object(LangfuseTracer, "get_client", return_value=mock_client):
        assert route(state) == "analyze"

    call = mock_client.start_as_current_observation.call_args
    assert call.kwargs["name"] == "route:after_evaluation"
    assert call.kwargs["trace_context"] == trace_context
    mock_obs.update.assert_called_once_with(
        output={
            "route": "analyze",
            "status": "RUNNING",
            "last_event_type": "evaluation_completed",
        }
    )


def test_traced_graph_route_exposes_resolvable_runtime_state_annotation() -> None:
    route = traced_graph_route("after_policy", lambda state: "load_catalog")

    assert get_type_hints(route)["state"] is GraphState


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

    with patch.object(LangfuseTracer, "get_client", return_value=mock_client):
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


def test_trace_run_and_iteration_hierarchy_mocked() -> None:
    LangfuseTracer.reset()
    mock_client = MagicMock()
    # Initially no trace is active
    mock_client.get_current_trace_id.side_effect = [None, "trace-run-1", "trace-run-1"]

    run_obs = MagicMock()
    iter_obs = MagicMock()

    mock_client.start_as_current_observation.side_effect = [
        MagicMock(__enter__=MagicMock(return_value=run_obs), __exit__=MagicMock()),
        MagicMock(__enter__=MagicMock(return_value=iter_obs), __exit__=MagicMock()),
    ]

    with patch.object(LangfuseTracer, "get_client", return_value=mock_client):
        with LangfuseTracer.trace_run("run-100", metadata={"key": "val"}) as r_obs:
            assert r_obs is run_obs
            with LangfuseTracer.trace_iteration("run-100", "iter-1") as i_obs:
                assert i_obs is iter_obs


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


def test_trace_run_injects_metadata_and_updates_root_output() -> None:
    LangfuseTracer.reset()
    mock_client = MagicMock()
    run_obs = MagicMock()
    mock_client.start_as_current_observation.return_value.__enter__.return_value = (
        run_obs
    )

    with (
        patch("langfuse.propagate_attributes") as mock_prop,
        patch.object(LangfuseTracer, "get_client", return_value=mock_client),
    ):
        mock_prop.return_value.__enter__ = MagicMock()
        mock_prop.return_value.__exit__ = MagicMock()

        with LangfuseTracer.trace_run("run-audit-meta") as obs:
            assert obs is run_obs

        # Verify propagate_attributes received user_id, release, version
        _, kwargs = mock_prop.call_args
        assert "user_id" in kwargs
        assert kwargs["user_id"] is not None
        assert "release" in kwargs.get("metadata", {})
        assert kwargs["metadata"]["release"] is not None
        assert "version" in kwargs
        assert kwargs["version"] is not None

        # Verify root observation output was updated before exit
        run_obs.update.assert_called()
        update_call = run_obs.update.call_args
        assert "output" in update_call.kwargs
        assert update_call.kwargs["output"] is not None
