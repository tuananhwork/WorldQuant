from __future__ import annotations

from unittest.mock import patch

from brain_research.application.tracing_core import LangfuseTracer
from brain_research.domain.alpha import default_catalog
from brain_research.domain.models import AlphaCandidate, CandidateSimulation
from brain_research.domain.models_core import ExternalOperationStatus
from brain_research.domain.run_state import initial_state
from brain_research.graph.nodes.evaluation_nodes import _evaluate


def test_evaluate_node_spawns_subspans_for_each_candidate():
    cands = [
        AlphaCandidate(
            candidate_id=f"cand-sp-{i}",
            expression=f"group_neutralize(ts_decay_linear(rank(close), {i + 5}), industry)",
            fingerprint=f"fp-sp-{i}",
            hypothesis_id="hyp-1",
        )
        for i in range(4)
    ]
    sims = [
        CandidateSimulation(
            operation_key=f"op-sp-{i}",
            candidate_id=f"cand-sp-{i}",
            execution_mode="REAL",
            status=ExternalOperationStatus.SUCCEEDED,
            metrics={
                "sharpe": 1.20 + i * 0.15,
                "fitness": 0.80 + i * 0.1,
                "turnover": 0.05,
            },
        )
        for i in range(4)
    ]

    state = initial_state(
        run_id="run-test-subspans",
        iteration_id="iteration-1",
        candidate=cands[0],
        candidate_batch=cands,
    )
    state["simulation_batch"] = [s.model_dump(mode="json") for s in sims]
    state["catalog"] = default_catalog().model_dump(mode="json")

    with patch.object(LangfuseTracer, "trace_span") as mock_trace_span:
        res = _evaluate(state)

        # One eval.candidate sub-span per candidate, identified by metadata (not by name)
        evaluate_alpha_spans = [
            call
            for call in mock_trace_span.call_args_list
            if call.kwargs.get("name") == "eval.candidate"
        ]
        assert len(evaluate_alpha_spans) == 4
        assert {c.kwargs["metadata"]["candidate_id"] for c in evaluate_alpha_spans} == {
            f"cand-sp-{i}" for i in range(4)
        }

        # Check batch_summary in output
        assert "batch_summary" in res
        assert len(res["batch_summary"]) == 4
        assert res["batch_count"] == 4
        assert res["passing_count"] >= 1

        # Check that best candidate is chosen by highest Sharpe among passing candidates
        assert res["candidate_id"] == "cand-sp-3"  # has highest sharpe 1.65


def test_evaluate_alpha_subspans_inherit_evaluate_parent_span_id():
    """Verify eval.candidate subspans are properly nested under evaluate node span."""
    from unittest.mock import MagicMock

    from brain_research.application.tracing import traced_graph_node

    mock_client = MagicMock()
    eval_node_obs = MagicMock()
    eval_node_obs.id = "eval-node-span-9999"
    eval_node_obs.trace_id = "trace-test-111"

    sub_span_obs = MagicMock()
    sub_span_obs.id = "sub-span-0001"
    sub_span_obs.trace_id = "trace-test-111"

    def fake_start_observation(*args, **kwargs):
        cm = MagicMock()
        if kwargs.get("name") == "evaluate":
            cm.__enter__.return_value = eval_node_obs
        else:
            cm.__enter__.return_value = sub_span_obs
        cm.__exit__.return_value = None
        return cm

    mock_client.start_as_current_observation.side_effect = fake_start_observation

    cands = [
        AlphaCandidate(
            candidate_id="cand-nest-1",
            expression="rank(close)",
            fingerprint="fp-nest-1",
            hypothesis_id="hyp-1",
        )
    ]
    sims = [
        CandidateSimulation(
            operation_key="op-nest-1",
            candidate_id="cand-nest-1",
            execution_mode="REAL",
            status=ExternalOperationStatus.SUCCEEDED,
            metrics={"sharpe": 1.5, "fitness": 1.1, "turnover": 0.05},
        )
    ]

    state = initial_state(
        run_id="run-test-nest",
        iteration_id="iteration-1",
        candidate=cands[0],
        candidate_batch=cands,
    )
    state["simulation_batch"] = [s.model_dump(mode="json") for s in sims]
    state["catalog"] = default_catalog().model_dump(mode="json")
    state["trace_context"] = {
        "trace_id": "trace-test-111",
        "parent_span_id": "root-run-span-000",
    }

    with patch.object(LangfuseTracer, "get_client", return_value=mock_client):
        wrapped = traced_graph_node("evaluate", "agent")(lambda s: _evaluate(s))
        wrapped(state)

        # Inspect calls to start_as_current_observation
        subspan_calls = [
            call
            for call in mock_client.start_as_current_observation.call_args_list
            if call.kwargs.get("name") == "eval.candidate"
        ]
        assert len(subspan_calls) == 1
        subspan_ctx = subspan_calls[0].kwargs.get("trace_context")
        assert subspan_ctx is not None
        parent_id = (
            subspan_ctx.get("parent_span_id")
            if isinstance(subspan_ctx, dict)
            else getattr(subspan_ctx, "parent_span_id", None)
        )
        # Parent MUST be evaluate node's span ID, NOT root run span ID!
        assert parent_id == "eval-node-span-9999"


def test_evaluate_node_records_scores_for_each_candidate_in_batch():
    """Verify that LangfuseTracer.record_score is called for every candidate in batch."""
    cands = [
        AlphaCandidate(
            candidate_id=f"cand-score-{i}",
            expression=f"group_neutralize(ts_decay_linear(rank(close), {i + 5}), industry)",
            fingerprint=f"fp-score-{i}",
            hypothesis_id="hyp-1",
        )
        for i in range(3)
    ]
    sims = [
        CandidateSimulation(
            operation_key=f"op-score-{i}",
            candidate_id=f"cand-score-{i}",
            execution_mode="REAL",
            status=ExternalOperationStatus.SUCCEEDED,
            metrics={
                "sharpe": 1.10 + i * 0.2,
                "fitness": 0.90 + i * 0.1,
                "turnover": 0.05,
                "margin": 0.0015,
                "drawdown": 0.04,
            },
        )
        for i in range(3)
    ]

    state = initial_state(
        run_id="run-test-batch-scores",
        iteration_id="iteration-1",
        candidate=cands[0],
        candidate_batch=cands,
    )
    state["simulation_batch"] = [s.model_dump(mode="json") for s in sims]
    state["catalog"] = default_catalog().model_dump(mode="json")
    state["trace_context"] = {
        "trace_id": "trace-test-score-111",
        "parent_span_id": "eval-span-000",
    }

    with patch.object(LangfuseTracer, "record_score") as mock_record_score:
        res = _evaluate(state)
        assert res["batch_count"] == 3

        # Check that record_score was called for all 3 candidates
        sharpe_calls = [
            call
            for call in mock_record_score.call_args_list
            if call.kwargs.get("name") == "sharpe_ratio"
        ]
        verdict_calls = [
            call
            for call in mock_record_score.call_args_list
            if call.kwargs.get("name") == "evaluation_verdict"
        ]
        drawdown_calls = [
            call
            for call in mock_record_score.call_args_list
            if call.kwargs.get("name") == "max_drawdown"
        ]

        assert len(sharpe_calls) == 3
        assert len(verdict_calls) == 3
        assert len(drawdown_calls) == 3
        assert {c.kwargs["comment"] for c in verdict_calls} == {
            f"cand-score-{i}" for i in range(3)
        }
