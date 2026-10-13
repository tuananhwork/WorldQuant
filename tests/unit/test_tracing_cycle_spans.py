"""Tests for Langfuse tracing inner cycle lineage metadata (ADR-204)."""

from brain_research.application.tracing import _extract_node_trace_metadata


def test_extract_node_trace_metadata_includes_cycle_lineage() -> None:
    """Verify that _extract_node_trace_metadata populates experiment_cycle and cycle_id

    so inner graph iterations are clearly partitioned on Langfuse.
    """
    state = {
        "run_id": "run-test-tracing",
        "iteration_id": "iteration-3",
        "experiments": [{"id": "exp-1"}, {"id": "exp-2"}, {"id": "exp-3"}],
    }

    meta = _extract_node_trace_metadata("simulate_alpha", state)
    assert meta["node"] == "simulate_alpha"
    assert meta["run_id"] == "run-test-tracing"
    assert meta["iteration_id"] == "iteration-3"
    assert meta["experiment_cycle"] == 3
    assert meta["cycle_id"] == "iteration-3:cycle-3"
