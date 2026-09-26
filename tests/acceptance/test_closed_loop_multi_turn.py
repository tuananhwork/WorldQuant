"""Acceptance test verifying the full multi-turn closed-loop research slice:
Experiment 1 (fails HIGH_TURNOVER) -> Finding synthesized -> Memory updated ->
Planner designs smoothing experiment -> Graph loops -> Experiment 2 (succeeds) ->
Finding validated -> Decision PROMOTE.
"""

from __future__ import annotations

from datetime import datetime, timezone

from brain_research.adapters.browser import BrowserAdapter
from brain_research.domain.alpha import ExpressionCompiler, default_catalog
from brain_research.domain.models import (
    ExecutionMode,
    ExternalOperationStatus,
    PolicySnapshot,
    ResearchClaim,
    ResearchPacket,
    SimulationRequest,
    SimulationResult,
)
from brain_research.graph.autonomous import build_autonomous_workflow
from brain_research.graph.state import initial_state


class DynamicMultiTurnBrowserAdapter(BrowserAdapter):
    """Dynamic fixture browser returning different results per candidate expression."""

    def __init__(self) -> None:
        self.call_count = 0

    def simulate(self, request: SimulationRequest) -> SimulationResult:
        self.call_count += 1
        expr = request.expression

        # If expression is raw without decay smoothing, fail with HIGH_TURNOVER
        decay = int(request.settings.get("decay", 0)) if request.settings else 0
        has_decay = "ts_decay_linear" in expr or (
            decay > 0 and request.candidate_id != "cand-raw-1"
        )
        if not has_decay:
            return SimulationResult(
                operation_key=request.operation_key,
                candidate_id=request.candidate_id,
                status=ExternalOperationStatus.SUCCEEDED,
                execution_mode=ExecutionMode.REAL,
                metrics={"sharpe": 1.65, "turnover": 0.95, "fitness": 0.85},
                metrics_source="worldquant_api",
                checks=[{"name": "HIGH_TURNOVER", "result": "FAIL"}],
            )
        else:
            # If expression has decay smoothing, pass with flying colors
            return SimulationResult(
                operation_key=request.operation_key,
                candidate_id=request.candidate_id,
                status=ExternalOperationStatus.SUCCEEDED,
                execution_mode=ExecutionMode.REAL,
                metrics={"sharpe": 1.52, "turnover": 0.38, "fitness": 1.30},
                metrics_source="worldquant_api",
                checks=[
                    {"name": "LOW_SHARPE", "result": "PASS"},
                    {"name": "HIGH_TURNOVER", "result": "PASS"},
                ],
            )


def test_closed_loop_multi_turn_experiment_finding_planner_cycle(sqlite_saver):
    # 1. Provide research packet
    packet = ResearchPacket(
        packet_id="packet-multi-turn",
        source_manifest=["source-sha-1"],
        claims=[
            ResearchClaim(
                claim_id="claim-1",
                text="Short-term intraday momentum has alpha potential.",
                source_ids=["src-1"],
                as_of=datetime.now(timezone.utc),
                leakage_checked=True,
            )
        ],
        hypothesis="Short-term intraday momentum has alpha potential",
        created_at=datetime.now(timezone.utc),
    )

    # Initial raw candidate that will fail on high turnover
    compiler = ExpressionCompiler(default_catalog())
    raw_candidate = compiler.compile(
        candidate_id="cand-raw-1",
        expression="rank(close - open)",
    )

    browser = DynamicMultiTurnBrowserAdapter()
    policy = PolicySnapshot(
        version="policy-v1",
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
        run_id="run-multi-turn-loop",
        iteration_id="iter-1",
        policy=policy,
        candidate=raw_candidate,
        workflow_mode="autonomous",
    )

    # Execute graph
    result = graph.invoke(
        state,
        {"configurable": {"thread_id": "thread-multi-turn-loop"}},
    )

    # Verify that multi-turn closed loop executed:
    # 1. Browser was called for experiments and robustness evaluations
    assert browser.call_count >= 2

    # 2. Both experiments were recorded with complete metrics and lineage
    assert len(result["experiments"]) >= 2
    exp1, exp2 = result["experiments"][0], result["experiments"][1]

    assert exp1["candidate"]["expression"] in ["rank(close - open)", "rank(close-open)"]
    assert exp1["metrics"]["turnover"] == 0.95
    assert exp1["evaluation"]["passed"] is False

    assert "ts_decay_linear" in exp2["candidate"]["expression"]
    assert exp2["metrics"]["turnover"] == 0.38
    assert exp2["metrics"]["sharpe"] == 1.52
    assert exp2["evaluation"]["passed"] is True
    assert exp2["parent_experiment_id"] == exp1["experiment_id"]

    # 3. Findings synthesized across the loop
    findings = result["findings"]
    assert len(findings) >= 1
    latest_finding = findings[-1]
    assert "validated" in latest_finding["conclusion"].lower()
    assert exp2["experiment_id"] in latest_finding["supporting_experiments"]

    # 4. Audit events track the full closed-loop chain
    event_types = [e["event_type"] for e in result["audit_events"]]
    assert event_types.count("EXPERIMENT_PLANNED") >= 1
    assert event_types.count("EXPERIMENT_ANALYZED") == 2
    assert event_types.count("DECISION_MADE") == 2
    assert "MEMORY_PERSISTED" in event_types
