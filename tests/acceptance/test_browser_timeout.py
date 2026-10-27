"""Acceptance: an ambiguous browser result stops the graph without retry."""

from __future__ import annotations

from brain_research.adapters.browser import FixtureBrowserAdapter
from brain_research.domain.models_core import DEFAULT_SIMULATION_SETTINGS
from brain_research.domain.models_execution import SimulationRequest
from brain_research.domain.run_state import initial_state
from brain_research.graph.operation_keys import (
    _simulation_operation_key,
    _simulation_request_hash,
)
from brain_research.graph.submission_workflow import build_submission_workflow


def test_browser_timeout_becomes_unknown_and_requires_review(sqlite_saver):
    browser = FixtureBrowserAdapter(simulation_timeout=True)
    graph = build_submission_workflow(browser=browser, checkpointer=sqlite_saver)
    config = {"configurable": {"thread_id": "browser-timeout-thread"}}

    result = graph.invoke(initial_state(), config)

    assert result["current_node"] == "reconcile"
    assert result["status"] == "NEEDS_REVIEW"
    assert result["simulation"]["status"] == "UNKNOWN_EXTERNAL_RESULT"
    assert result["simulation"]["error_code"] == "BROWSER_TIMEOUT"
    assert result["last_external_operation"]["status"] == "UNKNOWN_EXTERNAL_RESULT"
    expected_request = SimulationRequest(
        operation_key=_simulation_operation_key(
            "run-fixture", "iteration-1", "candidate-fixture"
        ),
        candidate_id="candidate-fixture",
        expression="rank(close)",
        settings=dict(DEFAULT_SIMULATION_SETTINGS),
    )
    assert result["last_external_operation"]["request_hash"] == (
        _simulation_request_hash(expected_request)
    )
    assert browser.simulation_calls == 1
    assert not any(
        event["event_type"] == "SUBMISSION_RECORDED" for event in result["audit_events"]
    )
