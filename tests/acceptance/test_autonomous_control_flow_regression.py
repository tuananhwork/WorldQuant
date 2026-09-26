"""Regression tests verifying autonomous graph control flow and candidate lifecycle.

Tests:
1. Candidate 1 static-invalid, Candidate 2 valid: graph continues to Candidate 2.
2. Candidate 1 duplicate, Candidate 2 unique: run does not END at duplicate.
3. Candidate 1 simulation returns deterministic failure: queue is drained.
4. Operational safety statuses (AUTH_REQUIRED, RATE_LIMITED, UNKNOWN_EXTERNAL_RESULT) remain terminal.
5. Evaluation fail with MUTATE_CANDIDATE does not revalidate/dedupe old candidate.
6. NEW_HYPOTHESIS routes directly to hypothesis path.
7. Graph/checkpointer restart prevents persisted fingerprint from passing as unique.
8. Bounded execution prevents infinite loops.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

from langgraph.graph import END

from brain_research.adapters.browser import BrowserAdapter
from brain_research.agents.alpha_agent import AlphaAgent
from brain_research.application.generation import GenerationResult
from brain_research.domain.alpha import (
    AlphaCandidate,
    BrainCatalog,
    ExpressionCompiler,
    default_catalog,
)
from brain_research.domain.models import (
    CandidateStatus,
    ExecutionMode,
    ExperimentDecision,
    ExternalOperationStatus,
    ResearchClaim,
    ResearchHypothesis,
    ResearchPacket,
    RunStatus,
    SimulationRequest,
    SimulationResult,
)
from brain_research.graph.autonomous import (
    _route_after_persist,
    build_autonomous_workflow,
)
from brain_research.graph.state import initial_state


def _dummy_packet() -> ResearchPacket:
    return ResearchPacket(
        packet_id="pkt-ctrl",
        source_manifest=["src-1"],
        claims=[
            ResearchClaim(
                claim_id="c1",
                text="Momentum",
                source_ids=["s1"],
                as_of=datetime.now(timezone.utc),
                leakage_checked=True,
            )
        ],
        hypothesis="Momentum signal",
        created_at=datetime.now(timezone.utc),
    )


class ScriptedControlFlowAdapter(BrowserAdapter):
    def __init__(self, responses: dict[str, dict[str, Any]] | None = None) -> None:
        self.responses = responses or {}
        self.simulated_expressions: list[str] = []

    def simulate(self, request: SimulationRequest) -> SimulationResult:
        self.simulated_expressions.append(request.expression)
        decay = request.settings.get("decay") if request.settings else None
        key = f"{request.expression}:decay={decay}" if decay else request.expression
        resp = self.responses.get(key, self.responses.get(request.expression, {}))
        status = resp.get("status", ExternalOperationStatus.SUCCEEDED)
        metrics = resp.get("metrics", {"sharpe": 1.5, "turnover": 0.3, "fitness": 1.1})
        checks = resp.get("checks", [{"name": "PASS", "result": "PASS"}])
        return SimulationResult(
            operation_key=request.operation_key,
            candidate_id=request.candidate_id,
            status=status,
            execution_mode=ExecutionMode.REAL,
            metrics=metrics,
            metrics_source="worldquant_api",
            checks=checks,
        )


def test_1_static_invalid_candidate_drains_queue(sqlite_saver):
    """Candidate 1 static-invalid, Candidate 2 valid: graph continues to Candidate 2."""
    compiler = ExpressionCompiler(default_catalog())
    cand1 = AlphaCandidate(
        candidate_id="c1-invalid",
        expression="INVALID_FUNC(close)",
        fingerprint="fp-c1-invalid",
    )
    cand2 = compiler.compile(candidate_id="c2-valid", expression="rank(close)")
    packet = _dummy_packet()

    state = initial_state(
        run_id="run-ctrl-1",
        candidate=cand1,
        workflow_mode="autonomous",
    )
    state["candidate_queue"] = [cand2.model_dump(mode="json")]
    state["research_packet"] = packet.model_dump(mode="json")

    browser = ScriptedControlFlowAdapter(
        {"rank(close)": {"metrics": {"sharpe": 1.5, "turnover": 0.3, "fitness": 1.1}}}
    )
    workflow = build_autonomous_workflow(
        browser=browser, checkpointer=sqlite_saver, seed_packet=packet
    )

    res = workflow.invoke(
        state, config={"configurable": {"thread_id": "thread-ctrl-1"}}
    )

    # Candidate 2 should have been simulated despite Candidate 1 being static invalid
    assert "rank(close)" in browser.simulated_expressions
    assert "INVALID_FUNC(close)" not in browser.simulated_expressions
    assert res["candidate"]["candidate_id"] == "c2-valid"
    # The invalid candidate is blocked, but the run remains exploratory while
    # the queued candidate is evaluated.
    assert res["status"] in {
        RunStatus.RUNNING.value,
        RunStatus.BLOCKED.value,
        RunStatus.COMPLETED_WITHOUT_SUBMISSION.value,
    }


def test_2_duplicate_candidate_drains_queue(sqlite_saver):
    """Candidate 1 duplicate, Candidate 2 unique: run does not END at duplicate."""
    compiler = ExpressionCompiler(default_catalog())
    cand1 = compiler.compile(candidate_id="c1-dup", expression="rank(close)")
    cand2 = compiler.compile(candidate_id="c2-uniq", expression="rank(open)")
    packet = _dummy_packet()

    state = initial_state(
        run_id="run-ctrl-2",
        candidate=cand1,
        workflow_mode="autonomous",
    )
    state["candidate_queue"] = [cand2.model_dump(mode="json")]
    state["research_packet"] = packet.model_dump(mode="json")

    # Mark c1 as duplicate by putting it in duplicate_check
    def duplicate_check(run_id: str, fp: str) -> bool:
        return fp == cand1.fingerprint

    browser = ScriptedControlFlowAdapter()
    workflow = build_autonomous_workflow(
        browser=browser,
        checkpointer=sqlite_saver,
        seed_packet=packet,
        duplicate_check=duplicate_check,
    )

    res = workflow.invoke(
        state, config={"configurable": {"thread_id": "thread-ctrl-2"}}
    )
    assert res is not None

    # Candidate 2 (rank(open)) should be simulated, Candidate 1 should be skipped as duplicate
    assert "rank(open)" in browser.simulated_expressions
    assert "rank(close)" not in browser.simulated_expressions


def test_3_simulation_failure_drains_queue(sqlite_saver):
    """Candidate 1 simulation returns deterministic failure: queue is drained."""
    compiler = ExpressionCompiler(default_catalog())
    cand1 = compiler.compile(candidate_id="c1-fail", expression="rank(close)")
    cand2 = compiler.compile(candidate_id="c2-ok", expression="rank(open)")
    packet = _dummy_packet()

    state = initial_state(
        run_id="run-ctrl-3",
        candidate=cand1,
        workflow_mode="autonomous",
    )
    state["candidate_queue"] = [cand2.model_dump(mode="json")]
    state["research_packet"] = packet.model_dump(mode="json")

    responses = {
        "rank(close)": {"status": ExternalOperationStatus.FAILED},
        "rank(open)": {
            "status": ExternalOperationStatus.SUCCEEDED,
            "metrics": {"sharpe": 1.5, "turnover": 0.3, "fitness": 1.1},
        },
    }
    browser = ScriptedControlFlowAdapter(responses)
    workflow = build_autonomous_workflow(
        browser=browser, checkpointer=sqlite_saver, seed_packet=packet
    )

    res = workflow.invoke(
        state, config={"configurable": {"thread_id": "thread-ctrl-3"}}
    )
    assert res is not None

    # Both candidates should have been simulated
    assert "rank(close)" in browser.simulated_expressions
    assert "rank(open)" in browser.simulated_expressions


def test_4_operational_safety_statuses_remain_fail_closed(sqlite_saver):
    """AUTH_REQUIRED, RATE_LIMITED, UNKNOWN_EXTERNAL_RESULT remain terminal."""
    compiler = ExpressionCompiler(default_catalog())
    cand1 = compiler.compile(candidate_id="c1-auth", expression="rank(close)")
    packet = _dummy_packet()

    state = initial_state(
        run_id="run-ctrl-4",
        candidate=cand1,
        workflow_mode="autonomous",
    )
    state["status"] = RunStatus.AUTH_REQUIRED.value
    state["research_packet"] = packet.model_dump(mode="json")

    browser = ScriptedControlFlowAdapter()
    workflow = build_autonomous_workflow(
        browser=browser, checkpointer=sqlite_saver, seed_packet=packet
    )

    res = workflow.invoke(
        state, config={"configurable": {"thread_id": "thread-ctrl-4"}}
    )

    assert res["status"] == RunStatus.AUTH_REQUIRED.value
    assert len(browser.simulated_expressions) == 0


def _parse_events(res: dict[str, Any]) -> list[dict[str, Any]]:
    parsed = []
    for e in res.get("audit_events", []):
        if isinstance(e, dict):
            parsed.append(e)
        else:
            parsed.append(
                {
                    "node": getattr(e, "node", None),
                    "event_type": getattr(e, "event_type", None),
                    "payload": getattr(e, "payload", {}),
                }
            )
    return parsed


def test_5_mutate_candidate_does_not_route_old_candidate_to_dedupe(sqlite_saver):
    """After evaluation fail with MUTATE_CANDIDATE, graph does not revalidate old candidate."""
    compiler = ExpressionCompiler(default_catalog())
    cand1 = compiler.compile(candidate_id="c1-low", expression="rank(close)")
    packet = _dummy_packet()

    state = initial_state(
        run_id="run-ctrl-5",
        candidate=cand1,
        workflow_mode="autonomous",
    )
    state["research_packet"] = packet.model_dump(mode="json")
    responses = {
        "rank(close)": {
            "metrics": {"sharpe": 0.40, "turnover": 0.90, "fitness": 0.20},
            "checks": [{"name": "LOW_SHARPE", "result": "FAIL"}],
        },
    }
    browser = ScriptedControlFlowAdapter(responses)
    workflow = build_autonomous_workflow(
        browser=browser, checkpointer=sqlite_saver, seed_packet=packet
    )

    res = workflow.invoke(
        state, config={"configurable": {"thread_id": "thread-ctrl-5"}}
    )

    # Exact assertions:
    # 1. Old candidate expression 'rank(close)' (and root wrapper variants) simulated within bounds
    assert browser.simulated_expressions.count("rank(close)") <= 2
    # 2. Candidate expression was mutated from rank(close) to new variant
    assert res["candidate"]["expression"] != "rank(close)"
    assert res["candidate"]["candidate_id"] != cand1.candidate_id
    assert res["candidate"]["fingerprint"] != cand1.fingerprint
    # 3. Audit events record decision
    events = _parse_events(res)
    decisions = [
        e["payload"].get("decision")
        for e in events
        if e.get("event_type") == "DECISION_MADE"
    ]
    assert any(
        d
        in (
            ExperimentDecision.MUTATE_CANDIDATE.value,
            ExperimentDecision.MODIFY_HYPOTHESIS.value,
        )
        for d in decisions
    )


def test_6_new_hypothesis_routes_to_hypothesis_path(sqlite_saver):
    """NEW_HYPOTHESIS decision routes directly to hypothesis path."""
    compiler = ExpressionCompiler(default_catalog())
    cand1 = compiler.compile(candidate_id="c1-fail", expression="rank(close)")
    packet = _dummy_packet()

    state = initial_state(
        run_id="run-ctrl-6",
        candidate=cand1,
        workflow_mode="autonomous",
    )
    state["research_packet"] = packet.model_dump(mode="json")
    state["research_decision"] = ExperimentDecision.NEW_HYPOTHESIS.value
    state["next_candidate_queued"] = False

    browser = ScriptedControlFlowAdapter()
    workflow = build_autonomous_workflow(
        browser=browser, checkpointer=sqlite_saver, seed_packet=packet
    )

    res = workflow.invoke(
        state, config={"configurable": {"thread_id": "thread-ctrl-6"}}
    )

    # Exact assertions:
    # 1. Verify hypothesis_agent ran (audit events contain HYPOTHESIS_ACCEPTED)
    events = _parse_events(res)
    hyp_events = [e for e in events if e.get("event_type") == "HYPOTHESIS_ACCEPTED"]
    assert len(hyp_events) > 0
    # 2. Old candidate 'rank(close)' was not simulated again
    assert browser.simulated_expressions.count("rank(close)") <= 1


def test_mutate_candidate_empty_mutation_falls_back_without_revalidating_old_candidate(
    sqlite_saver,
):
    """When mutation produces empty candidate list, graph falls back cleanly without revalidating old candidate."""
    compiler = ExpressionCompiler(default_catalog())
    cand1 = compiler.compile(candidate_id="c1-fail", expression="rank(close)")
    packet = _dummy_packet()

    class EmptyMutationAlphaAgent(AlphaAgent):
        def __init__(self, catalog: BrainCatalog) -> None:
            super().__init__(generator=None, catalog=catalog)

        def generate(self, packet, prior_experiments=None, cartography=None, **kwargs):
            excl = kwargs.get("excluded_expressions", []) or []
            if cand1.expression in excl:
                cand_fb = compiler.compile(
                    candidate_id="c2-fb", expression="rank(open)"
                )
                return GenerationResult(
                    candidates=[cand_fb],
                    rejected_expressions=[],
                    usage={},
                    prompt_hash="0" * 64,
                    prompt_version="pv1",
                    model_name="m1",
                    generated_at=datetime.now(timezone.utc),
                )
            return GenerationResult(
                candidates=[cand1],
                rejected_expressions=[],
                usage={},
                prompt_hash="0" * 64,
                prompt_version="pv1",
                model_name="m1",
                generated_at=datetime.now(timezone.utc),
            )

        def mutate(self, candidate, rejection_reasons=None):
            return []

    class DummyPlanner:
        def plan_next_experiment(
            self,
            hypothesis,
            prior_experiments,
            findings,
            decision,
            base_expression=None,
            **kwargs,
        ):
            from brain_research.domain.models import ExperimentPlan, ExperimentType

            return ExperimentPlan(
                plan_id="p1",
                hypothesis_id=hypothesis.hypothesis_id,
                experiment_type=ExperimentType.MUTATION,
                objective="test",
                rationale="r",
                proposed_expression=None,
            )

    alpha_agent = EmptyMutationAlphaAgent(default_catalog())
    state = initial_state(
        run_id="run-empty-mut",
        candidate=cand1,
        workflow_mode="autonomous",
    )
    state["research_packet"] = packet.model_dump(mode="json")
    responses = {
        "rank(close)": {
            "metrics": {"sharpe": 0.40, "turnover": 0.90, "fitness": 0.20},
            "checks": [{"name": "LOW_SHARPE", "result": "FAIL"}],
        },
        "rank(open)": {
            "metrics": {"sharpe": 0.30, "turnover": 0.95, "fitness": 0.10},
            "checks": [{"name": "LOW_SHARPE", "result": "FAIL"}],
        },
    }
    browser = ScriptedControlFlowAdapter(responses)
    workflow = build_autonomous_workflow(
        browser=browser,
        checkpointer=sqlite_saver,
        seed_packet=packet,
        alpha_agent=alpha_agent,
        experiment_planner=DummyPlanner(),
    )

    res = workflow.invoke(
        state, config={"configurable": {"thread_id": "thread-empty-mut"}}
    )

    # Exact assertions:
    # 1. Old candidate simulated exactly once, NOT sent to static_validate again
    assert browser.simulated_expressions.count("rank(close)") == 1
    # 2. Audit events contain MUTATION_EMPTY with reason MUTATION_PRODUCED_NO_CANDIDATE
    events = _parse_events(res)
    empty_events = [e for e in events if e.get("event_type") == "MUTATION_EMPTY"]
    assert len(empty_events) > 0
    payload = empty_events[0].get("payload", {})
    assert str(payload.get("reason")).startswith("MUTATION_PRODUCED_NO_CANDIDATE")
    assert payload.get("candidate_id") == cand1.candidate_id
    # 3. Decision fell back to NEW_HYPOTHESIS or ABANDON
    decision_events = [e for e in events if e.get("event_type") == "DECISION_MADE"]
    last_decision = decision_events[-1].get("payload", {}).get("decision")
    assert last_decision in (
        ExperimentDecision.NEW_HYPOTHESIS.value,
        ExperimentDecision.ABANDON.value,
    )


def test_continue_hypothesis_routes_to_expression_agent(sqlite_saver):
    """CONTINUE_HYPOTHESIS with next_candidate_queued=False routes to expression generation path."""
    compiler = ExpressionCompiler(default_catalog())
    cand1 = compiler.compile(candidate_id="c1-old", expression="rank(close)")
    cand2 = compiler.compile(candidate_id="c2-gen", expression="rank(volume)")
    packet = _dummy_packet()

    class CustomGenAgent(AlphaAgent):
        def __init__(self, catalog: BrainCatalog) -> None:
            super().__init__(generator=None, catalog=catalog)

        def generate(self, packet, prior_experiments=None, cartography=None, **kwargs):
            return GenerationResult(
                candidates=[cand2],
                rejected_expressions=[],
                usage={},
                prompt_hash="0" * 64,
                prompt_version="pv1",
                model_name="m1",
                generated_at=datetime.now(timezone.utc),
            )

    alpha_agent = CustomGenAgent(default_catalog())
    state = initial_state(
        run_id="run-cont-hyp",
        candidate=cand1,
        workflow_mode="autonomous",
    )
    hyp = ResearchHypothesis(
        hypothesis_id="hyp-cont-1",
        statement="Test statement",
        packet_id=packet.packet_id,
    )
    state["research_packet"] = packet.model_dump(mode="json")
    state["current_hypothesis"] = hyp.model_dump(mode="json")
    state["hypotheses"] = [hyp.model_dump(mode="json")]
    state["research_decision"] = ExperimentDecision.CONTINUE_HYPOTHESIS.value
    state["next_candidate_queued"] = False

    browser = ScriptedControlFlowAdapter(
        {"rank(volume)": {"metrics": {"sharpe": 1.5, "turnover": 0.3, "fitness": 1.1}}}
    )
    workflow = build_autonomous_workflow(
        browser=browser,
        checkpointer=sqlite_saver,
        seed_packet=packet,
        alpha_agent=alpha_agent,
    )

    res = workflow.invoke(
        state, config={"configurable": {"thread_id": f"thread-cont-hyp-{uuid4()}"}}
    )

    # Old candidate rank(close) was NOT simulated
    assert "rank(close)" not in browser.simulated_expressions
    # New generated candidate rank(volume) WAS simulated
    assert "rank(volume)" in browser.simulated_expressions
    assert res["candidate"]["candidate_id"] == "c2-gen"


def test_modify_hypothesis_routes_to_hypothesis_path(sqlite_saver):
    """MODIFY_HYPOTHESIS decision with next_candidate_queued=False routes to hypothesis_agent."""
    compiler = ExpressionCompiler(default_catalog())
    cand1 = compiler.compile(candidate_id="c1-old", expression="rank(close)")
    packet = _dummy_packet()

    state = initial_state(
        run_id="run-mod-hyp",
        candidate=cand1,
        workflow_mode="autonomous",
    )
    state["research_packet"] = packet.model_dump(mode="json")
    state["research_decision"] = ExperimentDecision.MODIFY_HYPOTHESIS.value
    state["next_candidate_queued"] = False

    browser = ScriptedControlFlowAdapter()
    workflow = build_autonomous_workflow(
        browser=browser, checkpointer=sqlite_saver, seed_packet=packet
    )

    res = workflow.invoke(
        state, config={"configurable": {"thread_id": "thread-mod-hyp"}}
    )

    # Verify hypothesis_agent ran (audit events contain HYPOTHESIS_ACCEPTED)
    events = res.get("audit_events", [])
    hyp_events = [
        e
        for e in events
        if (
            e.get("event_type")
            if isinstance(e, dict)
            else getattr(e, "event_type", None)
        )
        == "HYPOTHESIS_ACCEPTED"
    ]
    assert len(hyp_events) > 0
    # Old candidate rank(close) was simulated at most once during initial pass, never revalidated
    assert browser.simulated_expressions.count("rank(close)") <= 1


def test_next_candidate_queued_precedence_in_route_after_persist():
    """Verify that next_candidate_queued=True takes precedence over research_decision in routing."""
    compiler = ExpressionCompiler(default_catalog())
    cand = compiler.compile(candidate_id="c-queued", expression="rank(open)")

    state = initial_state(run_id="run-prec", candidate=cand)
    state["next_candidate_queued"] = True
    state["research_decision"] = ExperimentDecision.NEW_HYPOTHESIS.value

    routed = _route_after_persist(state)
    assert routed == "static_validate"


def test_operational_safety_statuses_terminal_in_route_after_persist():
    """Verify that operational statuses immediately route to END regardless of decision."""
    compiler = ExpressionCompiler(default_catalog())
    cand = compiler.compile(candidate_id="c-safety", expression="rank(close)")

    for safety_status in (
        RunStatus.AUTH_REQUIRED,
        RunStatus.RATE_LIMITED,
        RunStatus.UNKNOWN_EXTERNAL_RESULT,
    ):
        state = initial_state(
            run_id=f"run-safety-{safety_status.value}", candidate=cand
        )
        state["status"] = safety_status.value
        state["research_decision"] = ExperimentDecision.MUTATE_CANDIDATE.value

        routed = _route_after_persist(state)
        assert routed == END


def test_7_graph_restart_keeps_durable_dedupe(sqlite_saver):
    """Graph/checkpointer restart does not allow persisted fingerprint to pass as candidate unique."""
    compiler = ExpressionCompiler(default_catalog())
    cand1 = compiler.compile(candidate_id="c1-first", expression="rank(close)")
    packet = _dummy_packet()

    state = initial_state(
        run_id="run-ctrl-7",
        candidate=cand1,
        workflow_mode="autonomous",
    )
    state["research_packet"] = packet.model_dump(mode="json")

    seen_fingerprints: set[str] = set()

    def duplicate_check(run_id: str, fp: str) -> bool:
        return fp in seen_fingerprints

    browser = ScriptedControlFlowAdapter(
        {"rank(close)": {"metrics": {"sharpe": 0.5, "turnover": 0.9, "fitness": 0.2}}}
    )

    # First workflow instance
    workflow1 = build_autonomous_workflow(
        browser=browser,
        checkpointer=sqlite_saver,
        seed_packet=packet,
        duplicate_check=duplicate_check,
    )
    res1 = workflow1.invoke(
        state, config={"configurable": {"thread_id": "thread-ctrl-7"}}
    )
    assert res1 is not None
    seen_fingerprints.add(cand1.fingerprint)

    # Second candidate with same expression/fingerprint submitted on restart
    cand_dup = compiler.compile(candidate_id="c1-dup-restart", expression="rank(close)")
    state2 = initial_state(
        run_id="run-ctrl-7",
        candidate=cand_dup,
        workflow_mode="autonomous",
    )
    state2["research_packet"] = packet.model_dump(mode="json")

    # Second workflow instance (restart/rebuild with fresh graph)
    workflow2 = build_autonomous_workflow(
        browser=browser,
        checkpointer=sqlite_saver,
        seed_packet=packet,
        duplicate_check=duplicate_check,
    )
    res2 = workflow2.invoke(
        state2, config={"configurable": {"thread_id": "thread-ctrl-7-b"}}
    )

    # Should detect as duplicate on second run
    audit_events = res2.get("audit_events", [])
    dedupe_events = [
        e
        for e in audit_events
        if (e.event_type if hasattr(e, "event_type") else e.get("event_type"))
        == "CANDIDATE_DUPLICATE"
    ]
    cand = res2.get("candidate")
    cand_status = (
        cand.status
        if hasattr(cand, "status")
        else (cand.get("status") if isinstance(cand, dict) else None)
    )
    assert len(dedupe_events) > 0 or cand_status in (
        CandidateStatus.DUPLICATE,
        CandidateStatus.DUPLICATE.value,
    )


def test_8_bounded_execution_no_infinite_loop(sqlite_saver):
    """Invocation finishes within iteration/budget bound without infinite loops."""
    compiler = ExpressionCompiler(default_catalog())
    cand1 = compiler.compile(candidate_id="c1-loop", expression="rank(close)")
    packet = _dummy_packet()

    state = initial_state(
        run_id="run-ctrl-8",
        candidate=cand1,
        workflow_mode="autonomous",
    )
    state["research_packet"] = packet.model_dump(mode="json")
    state["research_budget"] = {
        "max_total_experiments": 3,
        "experiments_consumed": 0,
        "max_hypotheses": 2,
        "per_hypothesis_budget": 2,
    }

    browser = ScriptedControlFlowAdapter(
        {"rank(close)": {"metrics": {"sharpe": 0.2, "turnover": 0.9}}}
    )
    workflow = build_autonomous_workflow(
        browser=browser, checkpointer=sqlite_saver, seed_packet=packet
    )

    res = workflow.invoke(
        state, config={"configurable": {"thread_id": "thread-ctrl-8"}}
    )

    # Execution must finish cleanly
    assert res is not None
    assert len(browser.simulated_expressions) <= 5


def test_queue_three_candidates_invalid_invalid_valid(sqlite_saver):
    """Queue: invalid -> invalid -> valid. Candidate 3 is simulated without GraphRecursionError."""
    compiler = ExpressionCompiler(default_catalog())
    cand1 = AlphaCandidate(
        candidate_id="c1-inv", expression="INVALID_1(close)", fingerprint="fp-c1-inv"
    )
    cand2 = AlphaCandidate(
        candidate_id="c2-inv", expression="INVALID_2(close)", fingerprint="fp-c2-inv"
    )
    cand3 = compiler.compile(candidate_id="c3-val", expression="rank(close)")
    packet = _dummy_packet()

    state = initial_state(
        run_id="run-queue-3-inv", candidate=cand1, workflow_mode="autonomous"
    )
    state["candidate_queue"] = [
        cand2.model_dump(mode="json"),
        cand3.model_dump(mode="json"),
    ]
    state["research_packet"] = packet.model_dump(mode="json")

    browser = ScriptedControlFlowAdapter(
        {"rank(close)": {"metrics": {"sharpe": 1.5, "turnover": 0.3, "fitness": 1.1}}}
    )
    workflow = build_autonomous_workflow(
        browser=browser, checkpointer=sqlite_saver, seed_packet=packet
    )

    _ = workflow.invoke(
        state, config={"configurable": {"thread_id": "thread-queue-3-inv"}}
    )

    assert browser.simulated_expressions[0] == "rank(close)"
    assert not any("INVALID" in expr for expr in browser.simulated_expressions)


def test_queue_three_candidates_duplicate_duplicate_unique(sqlite_saver):
    """Queue: duplicate -> duplicate -> unique. Candidate 3 is simulated exactly once."""
    compiler = ExpressionCompiler(default_catalog())
    cand1 = compiler.compile(candidate_id="c1-dup", expression="rank(close)")
    cand2 = compiler.compile(candidate_id="c2-dup", expression="rank(close)")
    cand3 = compiler.compile(candidate_id="c3-uniq", expression="rank(open)")
    packet = _dummy_packet()

    state = initial_state(
        run_id="run-queue-3-dup", candidate=cand1, workflow_mode="autonomous"
    )
    state["candidate_queue"] = [
        cand2.model_dump(mode="json"),
        cand3.model_dump(mode="json"),
    ]
    state["research_packet"] = packet.model_dump(mode="json")

    seen_fps = {cand1.fingerprint}

    def duplicate_check(run_id: str, fp: str) -> bool:
        return fp in seen_fps

    browser = ScriptedControlFlowAdapter()
    workflow = build_autonomous_workflow(
        browser=browser,
        checkpointer=sqlite_saver,
        seed_packet=packet,
        duplicate_check=duplicate_check,
    )

    _ = workflow.invoke(
        state, config={"configurable": {"thread_id": "thread-queue-3-dup"}}
    )

    assert browser.simulated_expressions[0] == "rank(open)"
    assert "rank(close)" not in browser.simulated_expressions


def test_queue_three_candidates_failed_failed_succeeded(sqlite_saver):
    """Queue: simulation FAILED -> FAILED -> SUCCEEDED. All 3 tried in sequence."""
    compiler = ExpressionCompiler(default_catalog())
    cand1 = compiler.compile(candidate_id="c1-fail", expression="rank(close)")
    cand2 = compiler.compile(candidate_id="c2-fail", expression="rank(volume)")
    cand3 = compiler.compile(candidate_id="c3-succ", expression="rank(open)")
    packet = _dummy_packet()

    state = initial_state(
        run_id="run-queue-3-sim", candidate=cand1, workflow_mode="autonomous"
    )
    state["candidate_queue"] = [
        cand2.model_dump(mode="json"),
        cand3.model_dump(mode="json"),
    ]
    state["research_packet"] = packet.model_dump(mode="json")

    responses = {
        "rank(close)": {"status": ExternalOperationStatus.FAILED},
        "rank(volume)": {"status": ExternalOperationStatus.FAILED},
        "rank(open)": {
            "status": ExternalOperationStatus.SUCCEEDED,
            "metrics": {"sharpe": 1.5, "turnover": 0.3, "fitness": 1.1},
        },
    }
    browser = ScriptedControlFlowAdapter(responses)
    workflow = build_autonomous_workflow(
        browser=browser, checkpointer=sqlite_saver, seed_packet=packet
    )

    _ = workflow.invoke(
        state, config={"configurable": {"thread_id": "thread-queue-3-sim"}}
    )

    assert browser.simulated_expressions[:3] == [
        "rank(close)",
        "rank(volume)",
        "rank(open)",
    ]


def test_queue_mixed_invalid_duplicate_failed_valid(sqlite_saver):
    """Queue: invalid -> duplicate -> simulation FAILED -> valid."""
    compiler = ExpressionCompiler(default_catalog())
    cand1 = AlphaCandidate(
        candidate_id="c1-inv", expression="BAD_EXPR(close)", fingerprint="fp-bad"
    )
    cand2 = compiler.compile(candidate_id="c2-dup", expression="rank(close)")
    cand3 = compiler.compile(candidate_id="c3-fail", expression="rank(volume)")
    cand4 = compiler.compile(candidate_id="c4-ok", expression="rank(open)")
    packet = _dummy_packet()

    state = initial_state(
        run_id="run-mixed-4", candidate=cand1, workflow_mode="autonomous"
    )
    state["candidate_queue"] = [
        cand2.model_dump(mode="json"),
        cand3.model_dump(mode="json"),
        cand4.model_dump(mode="json"),
    ]
    state["research_packet"] = packet.model_dump(mode="json")

    seen_fps = {cand2.fingerprint}

    def duplicate_check(run_id: str, fp: str) -> bool:
        return fp in seen_fps

    responses = {
        "rank(volume)": {"status": ExternalOperationStatus.FAILED},
        "rank(open)": {
            "status": ExternalOperationStatus.SUCCEEDED,
            "metrics": {"sharpe": 1.5, "turnover": 0.3, "fitness": 1.1},
        },
    }
    browser = ScriptedControlFlowAdapter(responses)
    workflow = build_autonomous_workflow(
        browser=browser,
        checkpointer=sqlite_saver,
        seed_packet=packet,
        duplicate_check=duplicate_check,
    )

    _ = workflow.invoke(state, config={"configurable": {"thread_id": "thread-mixed-4"}})

    assert browser.simulated_expressions[0] == "rank(volume)"


def test_next_candidate_queued_flag_reset_on_node():
    """Verify that _static_validate node consumes/resets next_candidate_queued flag to False."""
    from brain_research.graph.autonomous import _static_validate

    compiler = ExpressionCompiler(default_catalog())
    cand = compiler.compile(candidate_id="c-flag", expression="rank(close)")

    state = initial_state(run_id="run-flag", candidate=cand)
    state["next_candidate_queued"] = True

    out = _static_validate(state)
    assert out.get("next_candidate_queued") is False


def test_typed_audit_event_dedupe_direct():
    """Verify that typed AuditEvent records in state.audit_events trigger deduplication."""
    from brain_research.domain.models import AuditEvent
    from brain_research.graph.autonomous import _dedupe

    compiler = ExpressionCompiler(default_catalog())
    cand = compiler.compile(candidate_id="c-audit", expression="rank(close)")

    audit_event = AuditEvent(
        event_id="ev-1",
        run_id="run-audit",
        node="dedupe",
        event_type="CANDIDATE_UNIQUE",
        payload={"fingerprint": cand.fingerprint},
    )

    state = initial_state(run_id="run-audit", candidate=cand)
    state["audit_events"] = [audit_event.model_dump(mode="json")]

    dedupe_node = _dedupe(duplicate_check=None)
    out = dedupe_node(state)

    assert out["candidate"]["status"] == CandidateStatus.DUPLICATE.value


def test_restart_graph_rebuild_persisted_audit_dedupe_without_closure(sqlite_saver):
    """Rebuilding graph without any process-local duplicate_check closure still detects dedupe via persisted AuditEvent."""
    compiler = ExpressionCompiler(default_catalog())
    cand1 = compiler.compile(candidate_id="c1-init", expression="rank(close)")
    packet = _dummy_packet()

    state = initial_state(
        run_id="run-durable-audit", candidate=cand1, workflow_mode="autonomous"
    )
    state["research_packet"] = packet.model_dump(mode="json")

    browser1 = ScriptedControlFlowAdapter(
        {"rank(close)": {"status": ExternalOperationStatus.FAILED}}
    )
    # NO duplicate_check callback provided!
    workflow1 = build_autonomous_workflow(
        browser=browser1,
        checkpointer=sqlite_saver,
        seed_packet=packet,
        duplicate_check=None,
    )

    res1 = workflow1.invoke(
        state, config={"configurable": {"thread_id": "thread-durable-audit"}}
    )
    assert res1 is not None
    assert "rank(close)" in browser1.simulated_expressions

    # Second invocation with fresh graph instance, fresh browser, duplicate_check=None (NO closure)
    cand_dup = compiler.compile(
        candidate_id="c1-dup-no-closure", expression="rank(close)"
    )
    state2 = initial_state(
        run_id="run-durable-audit", candidate=cand_dup, workflow_mode="autonomous"
    )
    state2["audit_events"] = res1["audit_events"]  # Inherit persisted audit events
    state2["research_packet"] = packet.model_dump(mode="json")

    browser2 = ScriptedControlFlowAdapter()
    workflow2 = build_autonomous_workflow(
        browser=browser2,
        checkpointer=sqlite_saver,
        seed_packet=packet,
        duplicate_check=None,
    )

    res2 = workflow2.invoke(
        state2, config={"configurable": {"thread_id": "thread-durable-audit-2"}}
    )

    # Candidate should be detected as duplicate via persisted AuditEvent records
    cand_res = res2.get("candidate")
    cand_status = (
        cand_res.status
        if hasattr(cand_res, "status")
        else (cand_res.get("status") if isinstance(cand_res, dict) else None)
    )
    assert cand_status in (CandidateStatus.DUPLICATE, CandidateStatus.DUPLICATE.value)
    # browser2 should NOT simulate rank(close) again
    assert "rank(close)" not in browser2.simulated_expressions


def test_browser_simulate_activity_preflight_blocks_paused_run():
    """External simulation is fail-closed when the run is paused."""
    from brain_research.graph.autonomous import _browser_simulate

    compiler = ExpressionCompiler(default_catalog())
    state = initial_state(
        run_id="run-preflight",
        candidate=compiler.compile(candidate_id="c-pre", expression="rank(close)"),
    )
    state["status"] = RunStatus.PAUSED.value
    browser = ScriptedControlFlowAdapter()
    out = _browser_simulate(browser)(state)
    assert browser.simulated_expressions == []
    assert any("PAUSED" in str(error) for error in out.get("errors", []))
    assert any(
        (
            event.get("event_type")
            if isinstance(event, dict)
            else getattr(event, "event_type", None)
        )
        == "ACTIVITY_PREFLIGHT_BLOCKED"
        for event in out["audit_events"]
    )


def test_browser_simulate_respects_remaining_candidate_budget():
    """Simulation boundary never submits more candidates than remaining budget."""
    from brain_research.graph.autonomous import _browser_simulate

    compiler = ExpressionCompiler(default_catalog())
    candidates = [
        compiler.compile(candidate_id=f"c-budget-{i}", expression=expr)
        for i, expr in enumerate(("rank(close)", "rank(open)", "rank(volume)"))
    ]
    state = initial_state(
        run_id="run-budget-boundary",
        candidate=candidates[0],
        candidate_batch=candidates,
    )
    state["research_budget"] = {
        "max_total_experiments": 1,
        "experiments_consumed": 0,
        "max_hypotheses": 1,
        "per_hypothesis_budget": 1,
    }
    browser = ScriptedControlFlowAdapter()
    _browser_simulate(browser)(state)
    assert len(browser.simulated_expressions) <= 1
