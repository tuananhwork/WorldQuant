from __future__ import annotations

from unittest.mock import patch

from brain_research.application.tracing import LangfuseTracer
from brain_research.domain.alpha import default_catalog
from brain_research.domain.models import (
    AlphaCandidate,
    CandidateSimulation,
    ExternalOperationStatus,
)
from brain_research.graph.nodes.evaluation_nodes import _evaluate
from brain_research.graph.state import initial_state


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
            metrics={"sharpe": 1.20 + i * 0.15, "fitness": 0.80 + i * 0.1, "turnover": 0.05},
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

        # Check that evaluate_alpha:<id> sub-spans were spawned for each of the 4 candidates
        evaluate_alpha_spans = [
            call for call in mock_trace_span.call_args_list
            if call.kwargs.get("name", "").startswith("evaluate_alpha:") or (call.args and call.args[0].startswith("evaluate_alpha:"))
        ]
        assert len(evaluate_alpha_spans) == 4

        # Check batch_summary in output
        assert "batch_summary" in res
        assert len(res["batch_summary"]) == 4
        assert res["batch_count"] == 4
        assert res["passing_count"] >= 1

        # Check that best candidate is chosen by highest Sharpe among passing candidates
        assert res["candidate_id"] == "cand-sp-3"  # has highest sharpe 1.65
