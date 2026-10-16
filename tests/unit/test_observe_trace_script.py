"""Unit tests verifying observe_trace.py summary and tree presentation logic (ADR-167).

Verifies:
1. print_summary properly identifies optimizer steps, optimize_agent, and variants.
2. print_tree groups active/unfinalized observations into synthetic in-progress containers.
"""

from __future__ import annotations

import io
from contextlib import redirect_stdout

from scripts.observe_trace import print_summary, print_tree


def test_print_summary_counts_optimizer_steps_and_variants() -> None:
    """print_summary must report optimizer steps and tested variants accurately."""
    trace_obj = {
        "id": "test_trace_123",
        "name": "worldquant:autonomous_run",
        "sessionId": "run-test",
        "userId": "test-user",
        "timestamp": "2026-10-16T12:00:00Z",
        "latency": 120.0,
        "totalCost": 0.05,
    }
    obs_list = [
        {"name": "simulate_alpha:cand-1", "type": "SPAN", "output": {"status": "SUCCEEDED"}},
        {"name": "simulate_alpha:cand-2", "type": "SPAN", "output": {"status": "SUCCEEDED"}},
        {"name": "evaluate_alpha:cand-1", "type": "SPAN", "output": {"passed": False, "sharpe": 1.20, "fitness": 0.81}},
        {"name": "optimizer:step:1", "type": "SPAN"},
        {"name": "optimizer:variant:cand-1-v0", "type": "SPAN"},
        {"name": "optimizer:variant:cand-1-v1", "type": "SPAN"},
        {"name": "optimize_agent", "type": "AGENT"},
    ]

    f = io.StringIO()
    with redirect_stdout(f):
        print_summary(trace_obj, obs_list)
    output = f.getvalue()

    assert "Total Simulations Run     : 2" in output
    assert "Optimizer Steps Run       : 2 (Variants Tested: 2)" in output
    assert "TOP CANDIDATES EVALUATED" in output
    assert "cand-1" in output


def test_print_tree_groups_unfinalized_parent_observations() -> None:
    """print_tree must group orphaned children into a synthetic (IN_PROGRESS) container."""
    obs_list = [
        {
            "id": "c1",
            "name": "worldquant:iteration-1",
            "type": "CHAIN",
            "latency": 10.0,
            "parentObservationId": None,
            "output": {"status": "COMPLETED"},
        },
        {
            "id": "span_under_c1",
            "name": "load_catalog",
            "type": "SPAN",
            "latency": 1.0,
            "parentObservationId": "c1",
        },
        # These two children point to unfinalized parent 'unresolved_parent_id'
        {
            "id": "child_1",
            "name": "simulate_alpha:test",
            "type": "SPAN",
            "latency": 5.0,
            "parentObservationId": "unresolved_parent_id",
            "metadata": {"iteration_id": "iteration-2"},
        },
        {
            "id": "child_2",
            "name": "evaluate",
            "type": "AGENT",
            "latency": 2.0,
            "parentObservationId": "unresolved_parent_id",
            "metadata": {"iteration_id": "iteration-2"},
        },
    ]

    f = io.StringIO()
    with redirect_stdout(f):
        print_tree(obs_list)
    output = f.getvalue()

    assert "worldquant:iteration-1" in output
    assert "worldquant:iteration-2 (IN_PROGRESS)" in output
    assert "simulate_alpha:test" in output
    assert "evaluate" in output
