"""Acceptance: an ambiguous browser result stops the graph without retry."""

from __future__ import annotations

from brain_research.adapters.browser import FixtureBrowserAdapter
from brain_research.graph.state import initial_state
from brain_research.graph.workflow import build_workflow


def test_browser_timeout_becomes_unknown_and_requires_review(sqlite_saver):
    browser = FixtureBrowserAdapter(simulation_timeout=True)
    graph = build_workflow(browser=browser, checkpointer=sqlite_saver)
    config = {"configurable": {"thread_id": "browser-timeout-thread"}}

    result = graph.invoke(initial_state(), config)

    assert result["current_node"] == "reconcile"
    assert result["status"] == "NEEDS_REVIEW"
    assert result["simulation"]["status"] == "UNKNOWN_EXTERNAL_RESULT"
    assert result["simulation"]["error_code"] == "BROWSER_TIMEOUT"
    assert result["last_external_operation"]["status"] == "UNKNOWN_EXTERNAL_RESULT"
    assert browser.simulation_calls == 1
    assert not any(
        event["event_type"] == "SUBMISSION_RECORDED" for event in result["audit_events"]
    )
