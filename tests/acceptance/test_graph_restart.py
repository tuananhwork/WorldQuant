"""Acceptance: a worker restart resumes from a durable LangGraph checkpoint."""

from __future__ import annotations

from brain_research.adapters.browser import FixtureBrowserAdapter
from brain_research.domain.models_core import ExternalOperationStatus
from brain_research.domain.run_state import initial_state
from brain_research.graph.submission_workflow import build_submission_workflow


def test_graph_restart_resumes_after_checkpoint(sqlite_saver, successful_simulation):
    browser = FixtureBrowserAdapter(simulation_result=successful_simulation)
    config = {"configurable": {"thread_id": "restart-acceptance-thread"}}

    interrupted_graph = build_submission_workflow(
        browser=browser,
        checkpointer=sqlite_saver,
        interrupt_after=["load_policy"],
    )
    checkpointed = interrupted_graph.invoke(initial_state(), config)

    assert checkpointed["current_node"] == "load_policy"
    assert checkpointed["status"] == "RUNNING"
    assert browser.simulation_calls == 0

    restarted_graph = build_submission_workflow(
        browser=browser, checkpointer=sqlite_saver
    )
    resumed = restarted_graph.invoke(None, config)

    assert resumed["simulation"]["status"] == ExternalOperationStatus.SUCCEEDED
    assert resumed["status"] == "BLOCKED"  # submit is disabled by default policy
    assert browser.simulation_calls == 1
    assert any(
        event["event_type"] == "POLICY_LOADED" for event in resumed["audit_events"]
    )
