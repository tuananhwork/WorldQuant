"""Acceptance: a fully gated fixture run reaches reconciled completion."""

from __future__ import annotations

from brain_research.adapters.browser import FixtureBrowserAdapter
from brain_research.domain.models_core import PolicySnapshot
from brain_research.domain.run_state import initial_state
from brain_research.graph.submission_workflow import build_submission_workflow


def test_gated_graph_submits_once_and_reconciles(
    sqlite_saver, successful_simulation, successful_submission
):
    browser = FixtureBrowserAdapter(
        simulation_result=successful_simulation,
        submit_result=successful_submission,
    )
    policy = PolicySnapshot(
        version="policy-fixture-submit-enabled",
        autonomous_submit_enabled=True,
        submit_contract_verified=True,
        browser_automation_enabled=True,
    )
    graph = build_submission_workflow(browser=browser, checkpointer=sqlite_saver)
    config = {"configurable": {"thread_id": "gated-submit-thread"}}

    result = graph.invoke(initial_state(policy=policy), config)

    assert result["status"] == "COMPLETED"
    assert result["submission"]["status"] == "SUCCEEDED"
    assert result["current_node"] == "reconcile"
    assert browser.simulation_calls == 1
    assert browser.submit_calls == 1


def test_graph_blocks_submit_when_write_contract_is_unverified(
    sqlite_saver, successful_simulation, successful_submission
):
    browser = FixtureBrowserAdapter(
        simulation_result=successful_simulation,
        submit_result=successful_submission,
    )
    policy = PolicySnapshot(
        version="policy-unverified-submit",
        autonomous_submit_enabled=True,
        browser_automation_enabled=True,
    )
    graph = build_submission_workflow(browser=browser, checkpointer=sqlite_saver)

    result = graph.invoke(
        initial_state(policy=policy),
        {"configurable": {"thread_id": "unverified-submit-thread"}},
    )

    assert result["status"] == "BLOCKED"
    assert browser.simulation_calls == 1
    assert browser.submit_calls == 0
