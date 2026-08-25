"""Acceptance tests for the complete research-to-submit graph."""

from __future__ import annotations

from datetime import datetime, timezone

from brain_research.adapters.browser import FixtureBrowserAdapter
from brain_research.domain.models import PolicySnapshot, ResearchClaim, ResearchPacket
from brain_research.graph.autonomous import build_autonomous_workflow
from brain_research.graph.state import initial_state


def test_autonomous_graph_runs_all_gates_and_persists_after_submit(
    sqlite_saver, successful_simulation, successful_submission
):
    packet = ResearchPacket(
        packet_id="packet-acceptance",
        source_manifest=["source-hash"],
        claims=[
            ResearchClaim(
                claim_id="claim-1",
                text="A cited price claim.",
                source_ids=["source-1"],
                as_of=datetime.now(timezone.utc),
                leakage_checked=True,
            )
        ],
        hypothesis="A bounded price signal.",
        created_at=datetime.now(timezone.utc),
    )
    browser = FixtureBrowserAdapter(
        simulation_result=successful_simulation,
        submit_result=successful_submission,
    )
    policy = PolicySnapshot(
        version="acceptance-policy",
        autonomous_submit_enabled=True,
        browser_automation_enabled=True,
    )
    graph = build_autonomous_workflow(
        browser=browser,
        checkpointer=sqlite_saver,
        seed_packet=packet,
    )

    result = graph.invoke(
        initial_state(policy=policy, workflow_mode="autonomous"),
        {"configurable": {"thread_id": "autonomous-acceptance"}},
    )

    assert result["status"] == "COMPLETED"
    assert result["submission"]["status"] == "SUCCEEDED"
    assert result["research_packet"]["packet_id"] == packet.packet_id
    assert result["evaluation"]["passed"] is True
    assert result["current_node"] == "persist_memory"
    assert browser.simulation_calls == 1
    assert browser.submit_calls == 1


def test_autonomous_graph_persists_terminal_research_block(sqlite_saver):
    persisted = []
    graph = build_autonomous_workflow(
        browser=FixtureBrowserAdapter(),
        checkpointer=sqlite_saver,
        persist=persisted.append,
    )

    result = graph.invoke(
        initial_state(
            policy=PolicySnapshot(
                version="research-block-policy", browser_automation_enabled=True
            ),
            workflow_mode="autonomous",
        ),
        {"configurable": {"thread_id": "autonomous-research-block"}},
    )

    assert result["status"] == "BLOCKED"
    assert result["current_node"] == "persist_memory"
    assert len(persisted) == 1
    assert persisted[0].audit_events[-1].event_type == "MEMORY_PERSISTED"
