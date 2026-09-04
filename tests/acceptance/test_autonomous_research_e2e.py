"""Acceptance test for the end-to-end closed-loop autonomous research system."""

from __future__ import annotations

from datetime import datetime, timezone

from brain_research.adapters.browser import FixtureBrowserAdapter
from brain_research.domain.alpha import ExpressionCompiler, default_catalog
from brain_research.domain.models import (
    ExecutionMode,
    ExternalOperationStatus,
    PolicySnapshot,
    ResearchClaim,
    ResearchPacket,
    SimulationResult,
)
from brain_research.graph.autonomous import build_autonomous_workflow
from brain_research.graph.state import initial_state


def test_closed_loop_research_run_with_finding_and_decision(sqlite_saver):
    # 1. Provide research packet
    packet = ResearchPacket(
        packet_id="packet-e2e-research",
        source_manifest=["source-sha-1"],
        claims=[
            ResearchClaim(
                claim_id="claim-1",
                text="Momentum with volume scaling generates predictive return.",
                source_ids=["src-1"],
                as_of=datetime.now(timezone.utc),
                leakage_checked=True,
            )
        ],
        hypothesis="Momentum with volume scaling generates predictive return",
        created_at=datetime.now(timezone.utc),
    )

    # 2. Browser returns high-Sharpe, compliant simulation
    sim_result = SimulationResult(
        operation_key="op-e2e-1",
        candidate_id="cand-e2e",
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.REAL,
        metrics={"sharpe": 1.55, "turnover": 0.35, "fitness": 1.25},
        metric_sets={
            "train": {"sharpe": 1.55, "fitness": 1.25, "turnover": 0.35},
            "test": {"sharpe": 1.30, "fitness": 1.05, "turnover": 0.35},
        },
        metrics_source="worldquant_api",
        evidence_refs=["fixture://simulation/op-e2e-1"],
        provenance="AUTHORITATIVE",
        fitness_mode="EMPIRICAL",
        train_dataset_id="e2e-train-v1",
        test_dataset_id="e2e-test-v1",
        checks=[{"name": "LOW_SHARPE", "result": "PASS"}],
    )

    candidate = ExpressionCompiler(default_catalog()).compile(
        candidate_id="cand-e2e",
        expression="ts_decay_linear(rank(close), 5)",
    )

    browser = FixtureBrowserAdapter(simulation_result=sim_result)
    policy = PolicySnapshot(
        version="e2e-policy",
        autonomous_submit_enabled=False,
        browser_automation_enabled=True,
    )

    persisted_states = []
    graph = build_autonomous_workflow(
        browser=browser,
        checkpointer=sqlite_saver,
        seed_packet=packet,
        persist=persisted_states.append,
    )

    state = initial_state(
        run_id="run-e2e-autonomous",
        iteration_id="iteration-1",
        policy=policy,
        candidate=candidate,
        workflow_mode="autonomous",
    )

    result = graph.invoke(
        state,
        {"configurable": {"thread_id": "thread-e2e-autonomous"}},
    )

    assert result["current_node"] == "persist_memory"
    assert result["status"] == "BLOCKED"

    assert "research_goal" in result
    assert result["research_goal"]["description"] is not None

    assert "current_hypothesis" in result
    assert result["current_hypothesis"]["hypothesis_id"] is not None

    assert "experiment_plan" in result
    assert result["experiment_plan"]["plan_id"] is not None

    assert len(result["experiments"]) == 1
    exp = result["experiments"][0]
    assert exp["candidate"]["candidate_id"] == "cand-e2e"
    assert exp["metrics"]["sharpe"] == 1.55
    assert exp["analysis"] != ""

    assert len(result["findings"]) >= 1
    finding = result["findings"][0]
    conclusion = finding["conclusion"].lower()
    assert (
        "validated" in conclusion
        or "preliminary" in conclusion
        or "sharpe" in conclusion
    )

    assert result["research_decision"] in ["PROMOTE", "CONTINUE_HYPOTHESIS"]

    event_types = [e["event_type"] for e in result["audit_events"]]
    assert "HYPOTHESIS_ACCEPTED" in event_types
    assert "EXPERIMENT_PLANNED" in event_types
    assert "EXPERIMENT_ANALYZED" in event_types
    assert "DECISION_MADE" in event_types
    assert "MEMORY_PERSISTED" in event_types

    assert len(persisted_states) == 1
    assert persisted_states[0].experiments[0].metrics["sharpe"] == 1.55
