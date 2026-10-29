"""Unit tests verifying observe_trace.py summary and tree presentation logic (ADR-167).

Verifies:
1. print_summary properly identifies optimizer steps, optimize_agent, and variants.
2. print_tree groups active/unfinalized observations into synthetic in-progress containers.
"""

from __future__ import annotations

import io
from contextlib import redirect_stdout

from scripts.observe_trace import (
    print_errors,
    print_recent,
    print_session,
    print_summary,
    print_tree,
)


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
        {
            "name": "simulate_alpha:cand-1",
            "type": "SPAN",
            "output": {"status": "SUCCEEDED"},
        },
        {
            "name": "simulate_alpha:cand-2",
            "type": "SPAN",
            "output": {"status": "SUCCEEDED"},
        },
        {
            "name": "evaluate_alpha:cand-1",
            "type": "SPAN",
            "output": {"passed": False, "sharpe": 1.20, "fitness": 0.81},
        },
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
    assert "iteration:iteration-2 (IN_PROGRESS)" in output
    assert "simulate_alpha:test" in output
    assert "evaluate" in output


def test_print_summary_displays_optimizer_variants_and_alpha_ids() -> None:
    """print_summary must report top optimizer variants and platform alpha IDs."""
    trace_obj = {
        "id": "trace_with_variants",
        "name": "worldquant:autonomous_run",
    }
    obs_list = [
        {
            "name": "simulate_alpha:cand-base",
            "type": "SPAN",
            "output": {"status": "SUCCEEDED", "alpha_id": "alpha-base-id"},
        },
        {
            "name": "evaluate_alpha:cand-base",
            "type": "SPAN",
            "output": {"passed": False, "sharpe": 1.10, "fitness": 0.60},
        },
        {
            "name": "simulate_alpha:cand-base-opt-s1v0",
            "type": "SPAN",
            "output": {
                "status": "SUCCEEDED",
                "alpha_id": "alpha-opt-id",
                "metrics": {
                    "sharpe": 1.65,
                    "fitness": 0.88,
                    "returns": 0.07,
                    "turnover": 0.25,
                    "margin": 0.0005,
                },
            },
        },
    ]

    f = io.StringIO()
    with redirect_stdout(f):
        print_summary(trace_obj, obs_list)
    output = f.getvalue()

    assert "TOP CANDIDATES EVALUATED" in output
    assert "Alpha ID: alpha-base-id" in output
    assert "TOP OPTIMIZER & ROBUSTNESS VARIANTS" in output
    assert "cand-base-opt-s1v0" in output
    assert "1.65" in output
    assert "Alpha ID: alpha-opt-id" in output


def test_print_recent_sorts_descending() -> None:
    """print_recent must display most recent observations first."""
    obs_list = [
        {
            "id": "o1",
            "name": "first_node",
            "type": "SPAN",
            "startTime": "2026-10-19T01:00:00Z",
        },
        {
            "id": "o2",
            "name": "latest_node",
            "type": "SPAN",
            "startTime": "2026-10-19T03:00:00Z",
            "output": {"status": "RUNNING"},
        },
        {
            "id": "o3",
            "name": "middle_node",
            "type": "SPAN",
            "startTime": "2026-10-19T02:00:00Z",
        },
    ]

    f = io.StringIO()
    with redirect_stdout(f):
        print_recent(obs_list, count=2)
    output = f.getvalue()

    assert "latest_node" in output
    assert "middle_node" in output
    assert "first_node" not in output


def _capture(fn, *args) -> str:  # type: ignore[no-untyped-def]
    f = io.StringIO()
    with redirect_stdout(f):
        fn(*args)
    return f.getvalue()


def test_print_summary_reads_stable_names_and_metadata_candidate_ids() -> None:
    """ADR-222 traces carry ids in metadata, not in observation names."""
    trace_obj = {
        "id": "trace-new",
        "name": "worldquant.iteration",
        "output": {"summary": "COMPLETED | 2 exp | 1 IS pass | best sharpe 1.65"},
    }
    obs_list = [
        {"id": "i1", "name": "iteration", "type": "CHAIN"},
        {"id": "c1", "name": "cycle-1", "type": "CHAIN"},
        {
            "id": "s1",
            "name": "wq.simulate",
            "type": "TOOL",
            "metadata": {"candidate_id": "cand-a"},
            "output": {"status": "SUCCEEDED", "alpha_id": "ALPHA1"},
        },
        {
            "id": "e1",
            "name": "eval.candidate",
            "type": "SPAN",
            "metadata": {"candidate_id": "cand-a"},
            "output": {"passed": True, "sharpe": 1.65, "fitness": 1.1},
        },
        {"id": "p1", "name": "optimizer.step", "type": "SPAN"},
        {
            "id": "v1",
            "name": "optimizer.variant",
            "type": "SPAN",
            "metadata": {"candidate_id": "cand-a-opt-s1v0"},
        },
    ]

    output = _capture(print_summary, trace_obj, obs_list)

    assert "Outcome   : COMPLETED | 2 exp | 1 IS pass | best sharpe 1.65" in output
    assert "Total Simulations Run     : 1" in output
    assert "Total Evaluations Run     : 1" in output
    assert "Optimizer Steps Run       : 1 (Variants Tested: 1)" in output
    assert "cand-a" in output and "Alpha ID: ALPHA1" in output


def test_print_tree_prefers_status_message() -> None:
    obs_list = [
        {
            "id": "e1",
            "name": "eval.candidate",
            "type": "EVALUATOR",
            "level": "WARNING",
            "statusMessage": "REJECTED cand-a: THRESHOLD_FAILED:sharpe | sharpe=1.04",
            "output": {"passed": False, "sharpe": 1.04},
        }
    ]
    output = _capture(print_tree, obs_list)
    assert "[WARNING] -> REJECTED cand-a: THRESHOLD_FAILED:sharpe | sharpe=1.04" in output


def test_print_errors_ignores_informational_status_messages() -> None:
    obs_list = [
        {"id": "ok", "name": "eval.candidate", "statusMessage": "PASSED cand-a"},
        {"id": "dbg", "name": "wq.simulate", "level": "DEBUG", "statusMessage": "cached"},
        {
            "id": "bad",
            "name": "wq.simulate",
            "level": "ERROR",
            "statusMessage": "FAILED cand-b: INVALID_EXPRESSION",
        },
    ]
    output = _capture(print_errors, obs_list)
    assert "Found 1 issues" in output
    assert "msg=FAILED cand-b: INVALID_EXPRESSION" in output


def test_print_session_lists_cycles_then_run_summary() -> None:
    traces = [
        {
            "id": "t-summary",
            "name": "worldquant.run_summary",
            "timestamp": "2026-10-28T03:00:00Z",
            "output": {"summary": "COMPLETED | 5 exp | 1 IS pass"},
        },
        {
            "id": "t-cycle-1",
            "name": "worldquant.iteration",
            "timestamp": "2026-10-28T01:00:00Z",
            "metadata": {"lane": "0"},
            "latency": 600.0,
            "output": {"summary": "COMPLETED | 3 exp | 0 IS passes"},
        },
    ]
    output = _capture(print_session, "run-x", traces)
    lines = output.splitlines()
    cycle_idx = next(i for i, line in enumerate(lines) if "t-cycle-1" in line)
    summary_idx = next(i for i, line in enumerate(lines) if "t-summary" in line)
    assert cycle_idx < summary_idx
    assert "lane0" in lines[cycle_idx]
    assert "COMPLETED | 3 exp | 0 IS passes" in lines[cycle_idx]

