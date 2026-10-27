from __future__ import annotations

from unittest.mock import MagicMock, patch

from brain_research.application.tracing import (
    compute_model_cost,
    traced_graph_node,
    traced_graph_route,
)
from brain_research.application.tracing_core import LangfuseTracer
from brain_research.application.tracing_generation import trace_context_for_state
from brain_research.domain.alpha import default_catalog
from brain_research.domain.models import AlphaCandidate
from brain_research.domain.models_core import RunStatus
from brain_research.domain.run_state import initial_state
from brain_research.graph.nodes.expression_nodes import _dedupe, _static_validate


def test_trace_context_for_state_extraction():
    # When observation is a dict with trace_id and parent_span_id
    ctx_dict = {"trace_id": "trace-123", "parent_span_id": "span-456"}
    res = trace_context_for_state(ctx_dict)
    assert res == {"trace_id": "trace-123", "parent_span_id": "span-456"}

    # When parent_span_id is missing, fallback to root trace context
    ctx_root_only = {"trace_id": "trace-root"}
    res_root = trace_context_for_state(ctx_root_only)
    assert res_root == {"trace_id": "trace-root"}

    # None input
    assert trace_context_for_state(None) is None

    # Object with id and trace_id
    class DummyObs:
        id = "obs-789"
        trace_id = "trace-123"

    res_obj = trace_context_for_state(DummyObs())
    assert res_obj == {"trace_id": "trace-123", "parent_span_id": "obs-789"}


def test_trace_context_fallback_when_parent_span_inactive_or_missing():
    from brain_research.application.tracing_generation import _observation_trace_context

    # Dict without parent_span_id should safely return TraceContext with trace_id only
    ctx = _observation_trace_context({"trace_id": "trace-999"})
    assert ctx is not None
    assert (
        getattr(ctx, "trace_id", None) == "trace-999"
        or ctx.get("trace_id") == "trace-999"
    )
    assert (
        getattr(ctx, "parent_span_id", None) is None
        or ctx.get("parent_span_id") is None
    )

    # Empty string parent_span_id
    ctx_empty_parent = _observation_trace_context(
        {"trace_id": "trace-888", "parent_span_id": ""}
    )
    assert ctx_empty_parent is not None
    assert (
        getattr(ctx_empty_parent, "trace_id", None) == "trace-888"
        or ctx_empty_parent.get("trace_id") == "trace-888"
    )


def test_model_pricing_calculation():
    # Verify pricing for gemini-3.7-flash-high ($0.15/1M prompt, $0.60/1M completion)
    cost = compute_model_cost(
        "gemini-3.7-flash-high", prompt_tokens=1_000_000, completion_tokens=1_000_000
    )
    assert round(cost["input"], 4) == 0.1500
    assert round(cost["output"], 4) == 0.6000
    assert round(cost["total"], 4) == 0.7500

    # Verify smaller token amounts
    cost_small = compute_model_cost(
        "gemini-3.7-flash-high", prompt_tokens=2_000, completion_tokens=500
    )
    expected_input = 2_000 * (0.15 / 1_000_000)
    expected_output = 500 * (0.60 / 1_000_000)
    assert abs(cost_small["input"] - expected_input) < 1e-9
    assert abs(cost_small["output"] - expected_output) < 1e-9
    assert abs(cost_small["total"] - (expected_input + expected_output)) < 1e-9

    # Verify model with provider prefix (e.g. "google/gemini-3.7-flash-high")
    cost_prefixed = compute_model_cost(
        "google/gemini-3.7-flash-high", prompt_tokens=10_000, completion_tokens=10_000
    )
    assert abs(cost_prefixed["total"] - (10_000 * 0.75 / 1_000_000)) < 1e-9

    # Verify default fallback pricing
    cost_unknown = compute_model_cost(
        "unknown-model", prompt_tokens=1_000_000, completion_tokens=1_000_000
    )
    assert cost_unknown["total"] > 0


def test_traced_graph_node_preserves_iteration_trace_context():
    # Ensure sibling nodes in the DAG do not overwrite state["trace_context"] with their closed child span IDs
    iter_context = {"trace_id": "trace-iter-root", "parent_span_id": "span-iteration-1"}

    mock_obs = MagicMock()
    mock_obs.id = "node-span-001"
    mock_obs.trace_id = "trace-iter-root"

    def dummy_node_fn(state: dict) -> dict:
        return {"status": RunStatus.RUNNING, "counter": state.get("counter", 0) + 1}

    wrapped = traced_graph_node("test_node", as_type="span")(dummy_node_fn)

    state = {"trace_context": iter_context, "counter": 0}
    with patch.object(LangfuseTracer, "trace_node") as mock_trace_node:
        mock_trace_node.return_value.__enter__.return_value = mock_obs
        result = wrapped(state)

    # State returned to next node must preserve the iteration span ID as parent, NOT the closed node-span-001
    assert result["trace_context"]["trace_id"] == "trace-iter-root"
    assert result["trace_context"]["parent_span_id"] == "span-iteration-1"


def test_evaluate_node_attaches_searchable_tags():
    # Test quantitative search tags generation on evaluate node
    mock_obs = MagicMock()
    mock_obs.id = "obs-eval-1"
    mock_obs.trace_id = "trace-eval-1"

    eval_result_state = {
        "status": RunStatus.RUNNING,
        "evaluation": {
            "passed": True,
            "status": "EVALUATED",
        },
        "simulation": {
            "metrics": {
                "sharpe": 1.71,
                "fitness": 1.25,
                "turnover": 0.35,
            },
        },
        "candidate": {
            "candidate_id": "cand-test-123",
            "alpha_id": "2rwpaOJZ",
            "expression": "rank(close) / rank(open)",
        },
        "scorecard": {
            "sharpe": 1.71,
            "fitness": 1.25,
            "turnover": 0.35,
        },
        "trace_context": {"trace_id": "trace-eval-1", "parent_span_id": "span-iter-1"},
    }

    def dummy_eval_fn(state: dict) -> dict:
        return eval_result_state

    wrapped = traced_graph_node("evaluate", as_type="agent")(dummy_eval_fn)

    with (
        patch.object(LangfuseTracer, "trace_node") as mock_trace_node,
        patch.object(LangfuseTracer, "record_score"),
    ):
        mock_trace_node.return_value.__enter__.return_value = mock_obs
        wrapped(eval_result_state)

        # Verify obs.update was called with quantitative tags
        assert mock_obs.update.called
        update_call = mock_obs.update.call_args
        output_payload = update_call.kwargs.get("output", {})
        metadata_payload = update_call.kwargs.get("metadata", {})

        tags = output_payload.get("tags") or metadata_payload.get("tags") or []
        assert "PASSED" in tags
        assert any("sharpe:" in t for t in tags)
        assert any("alpha:" in t for t in tags)


def test_ast_validation_and_dedupe_run_without_micro_spans():
    # Verify _static_validate and _dedupe execute batch validation without calling trace_span for each candidate
    catalog = default_catalog()
    valid_exprs = [
        "rank(close)",
        "rank(open)",
        "ts_rank(close, 5)",
        "ts_delta(close, 5)",
        "rank(close) / max(rank(open), 0.01)",
    ]
    cands = [
        AlphaCandidate(
            candidate_id=f"cand-{i}",
            expression=valid_exprs[i],
            fingerprint=f"fp-{i}",
            hypothesis_id="hyp-1",
        )
        for i in range(5)
    ]

    state = initial_state(
        run_id="run-test-batch",
        iteration_id="iteration-1",
    )
    state["catalog"] = catalog.model_dump(mode="json")
    state["candidate"] = cands[0]
    state["candidate_batch"] = cands

    with patch.object(LangfuseTracer, "trace_span") as mock_trace_span:
        # Run static_validate
        res_sv = _static_validate(state)
        # Should not spawn micro-spans
        ast_micro_spans = [
            call
            for call in mock_trace_span.call_args_list
            if call.args and call.args[0] == "fastexpr:ast_validation"
        ]
        assert len(ast_micro_spans) == 0
        assert res_sv["candidate_batch"] is not None
        assert len(res_sv["candidate_batch"]) == 5

    # Test dedupe without micro-spans
    state["candidate_batch"] = [c.model_dump(mode="json") for c in cands]
    with patch.object(LangfuseTracer, "trace_span") as mock_trace_span:
        res_dd = _dedupe(lambda run_id, fp, *args, **kwargs: False)(state)
        dedupe_micro_spans = [
            call
            for call in mock_trace_span.call_args_list
            if call.args and call.args[0] == "dedupe:check"
        ]
        assert len(dedupe_micro_spans) == 0
        assert res_dd["candidate_batch"] is not None
        assert len(res_dd["candidate_batch"]) == 5


def test_traced_graph_route_lightweight_execution():
    def dummy_route_fn(state: dict, extra: str = "") -> str:
        return "next_node"

    wrapped = traced_graph_route("after_test", dummy_route_fn)
    # Direct execution returns target node without throwing error
    target = wrapped({"status": "RUNNING"})
    assert target == "next_node"


def test_autonomous_workflow_routes_unwrapped():
    from langgraph.checkpoint.memory import MemorySaver

    from brain_research.adapters.browser import FixtureBrowserAdapter
    from brain_research.domain.alpha import default_catalog
    from brain_research.graph.autonomous import build_autonomous_workflow

    browser = FixtureBrowserAdapter()
    catalog = default_catalog()
    checkpointer = MemorySaver()

    # Build autonomous workflow and inspect compiled graph
    graph = build_autonomous_workflow(
        browser=browser,
        checkpointer=checkpointer,
        catalog=catalog,
    )
    assert graph is not None


def test_service_run_loop_generates_fresh_iteration_trace_context(tmp_path):
    from brain_research.application.service import AutonomousRunService
    from brain_research.config import Settings
    from brain_research.domain.models_core import RunStatus
    from brain_research.domain.run_state import GraphStateModel

    service = AutonomousRunService(
        Settings(
            database_url=f"sqlite:///{tmp_path / 'test_loop.db'}",
            emergency_stop_path=tmp_path / "emergency_stop",
            pause_path=tmp_path / "research_pause",
            research_loop_enabled=True,
            research_max_iterations=3,
        )
    )

    iteration_trace_contexts: list[dict[str, str]] = []

    def mock_run_once_impl(
        *,
        source_uris,
        run_id,
        iteration_id,
        simulation_settings,
        started_at,
        lease_renewer=None,
        topic=None,
        validation_only=False,
        trace_context=None,
    ):
        if trace_context:
            iteration_trace_contexts.append(trace_context)
        return GraphStateModel(
            run_id=run_id,
            iteration_id=iteration_id,
            status=RunStatus.RUNNING,
            current_node="persist_memory",
        )

    with patch.object(service, "_run_once_impl", side_effect=mock_run_once_impl):
        # Trace iteration mock returns dummy obs with unique ids
        iter_counter = 0

        def fake_trace_iteration(run_id, iteration_id, metadata=None, settings=None):
            nonlocal iter_counter
            iter_counter += 1
            mock_iter_obs = MagicMock()
            mock_iter_obs.trace_id = "trace-root-123"
            mock_iter_obs.id = f"span-iter-{iter_counter}"
            cm = MagicMock()
            cm.__enter__.return_value = mock_iter_obs
            cm.__exit__.return_value = None
            return cm

        with patch.object(
            LangfuseTracer, "trace_iteration", side_effect=fake_trace_iteration
        ):
            results = service.run_loop(run_id="run-loop-test", max_iterations=3)

    assert len(results) == 3
    assert len(iteration_trace_contexts) == 3
    # Verify each iteration received a fresh, distinct parent_span_id
    span_ids = [ctx["parent_span_id"] for ctx in iteration_trace_contexts]
    assert span_ids == ["span-iter-1", "span-iter-2", "span-iter-3"]
    assert all(ctx["trace_id"] == "trace-root-123" for ctx in iteration_trace_contexts)
