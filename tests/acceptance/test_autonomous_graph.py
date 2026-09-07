"""Acceptance tests for the complete research-to-submit graph."""

from __future__ import annotations

from datetime import datetime, timezone

from brain_research.adapters.browser import FixtureBrowserAdapter
from brain_research.application.generation import GenerationResult
from brain_research.domain.alpha import ExpressionCompiler, default_catalog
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
        submit_contract_verified=True,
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
    assert browser.simulation_calls >= 1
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


def test_autonomous_graph_blocks_when_llm_token_budget_is_exceeded(sqlite_saver):
    packet = ResearchPacket(
        packet_id="packet-budget",
        source_manifest=["source-hash"],
        claims=[
            ResearchClaim(
                claim_id="claim-budget",
                text="A cited price claim.",
                source_ids=["source-1"],
                as_of=datetime.now(timezone.utc),
                leakage_checked=True,
            )
        ],
        hypothesis="A bounded price signal.",
        created_at=datetime.now(timezone.utc),
    )
    candidate = ExpressionCompiler(default_catalog()).compile(
        candidate_id="candidate-budget",
        expression="rank(close)",
    )

    class OverBudgetGenerator:
        current_model_name = "fixture-model"

        def generate(self, _packet):
            return GenerationResult(
                prompt_version="fixture-prompt",
                prompt_hash="a" * 64,
                model_name="fixture-model",
                generated_at=datetime.now(timezone.utc),
                candidates=[candidate],
                usage={"total_tokens": 2},
            )

    browser = FixtureBrowserAdapter()
    graph = build_autonomous_workflow(
        browser=browser,
        checkpointer=sqlite_saver,
        seed_packet=packet,
        generator=OverBudgetGenerator(),
    )
    policy = PolicySnapshot(
        version="budget-policy",
        browser_automation_enabled=True,
        limits={"max_llm_tokens": 1},
    )

    result = graph.invoke(
        initial_state(policy=policy, workflow_mode="autonomous"),
        {"configurable": {"thread_id": "autonomous-budget"}},
    )

    assert result["status"] == "BLOCKED"
    assert result["audit_events"][-2]["event_type"] == "BUDGET_EXCEEDED"
    assert browser.simulation_calls == 0


def test_autonomous_graph_blocks_when_provider_cost_budget_is_exceeded(
    sqlite_saver,
):
    packet = ResearchPacket(
        packet_id="packet-cost-budget",
        source_manifest=["source-hash"],
        claims=[
            ResearchClaim(
                claim_id="claim-cost-budget",
                text="A cited price claim.",
                source_ids=["source-1"],
                as_of=datetime.now(timezone.utc),
                leakage_checked=True,
            )
        ],
        hypothesis="A bounded price signal.",
        created_at=datetime.now(timezone.utc),
    )
    candidate = ExpressionCompiler(default_catalog()).compile(
        candidate_id="candidate-cost-budget",
        expression="rank(close)",
    )

    class OverCostGenerator:
        current_model_name = "fixture-model"

        def generate(self, _packet):
            return GenerationResult(
                prompt_version="fixture-prompt",
                prompt_hash="b" * 64,
                model_name="fixture-model",
                generated_at=datetime.now(timezone.utc),
                candidates=[candidate],
                usage={"cost": 2.0},
            )

    browser = FixtureBrowserAdapter()
    graph = build_autonomous_workflow(
        browser=browser,
        checkpointer=sqlite_saver,
        seed_packet=packet,
        generator=OverCostGenerator(),
    )
    policy = PolicySnapshot(
        version="cost-budget-policy",
        browser_automation_enabled=True,
        limits={"max_llm_cost": 1.0},
    )

    result = graph.invoke(
        initial_state(policy=policy, workflow_mode="autonomous"),
        {"configurable": {"thread_id": "autonomous-cost-budget"}},
    )

    assert result["status"] == "BLOCKED"
    assert result["audit_events"][-2]["event_type"] == "BUDGET_EXCEEDED"
