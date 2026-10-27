"""Routing integrity audit: PROMOTE validation, near-pass policy, optimizer and backlog routing."""

from __future__ import annotations

from typing import Any

from langgraph.graph import END

from brain_research.application.optimizer import OptimizationResult
from brain_research.domain.models import AlphaCandidate, CandidateExperiment
from brain_research.domain.models_core import (
    CandidateStatus,
    ExecutionMode,
    ExternalOperationStatus,
    RunStatus,
)
from brain_research.domain.models_execution import EvaluationDecision, SimulationResult
from brain_research.domain.run_state import GraphState, initial_state
from brain_research.graph.nodes.decision_nodes import _research_decision_impl
from brain_research.graph.nodes.persistence_nodes import (
    _persist_memory,
    _route_after_optimize,
)
from brain_research.graph.nodes.persistence_routes import (
    _route_after_manager,
    _route_after_persist,
    _route_after_research_decision,
)
from brain_research.llm_contracts.strategist import (
    CandidateBatchDisposition,
    CandidateDispositionType,
    StrategicDecisionType,
    SynthesisReflectionDecision,
)


def _cand(cid: str) -> AlphaCandidate:
    return AlphaCandidate(
        candidate_id=cid,
        expression="rank(ts_delta(close, 5))",
        fingerprint=f"fp-{cid}",
        status=CandidateStatus.EVALUATED,
    )


def _sim(cid: str, sharpe: float, fitness: float = 0.9) -> SimulationResult:
    return SimulationResult(
        operation_key=f"op-{cid}",
        candidate_id=cid,
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.REAL,
        metrics={"sharpe": sharpe, "fitness": fitness, "turnover": 0.3, "pnl": 2.0e6},
    )


def _eval(
    cid: str,
    sharpe: float,
    passed: bool,
    reasons: list[str] | None = None,
    fitness: float = 0.9,
) -> EvaluationDecision:
    return EvaluationDecision(
        candidate_id=cid,
        policy_version="v1",
        passed=passed,
        scorecard={"sharpe": sharpe, "fitness": fitness},
        rejection_reasons=reasons or [],
    )


def _state(
    cid: str,
    *,
    sharpe: float,
    passed: bool,
    decision: str | None = None,
    fitness: float = 0.9,
    reasons: list[str] | None = None,
    report: dict[str, Any] | None = None,
) -> GraphState:
    st = initial_state(
        candidate=_cand(cid), workflow_mode="autonomous", run_id="run-audit"
    )
    st["simulation"] = _sim(cid, sharpe, fitness).model_dump(mode="json")
    st["evaluation"] = _eval(
        cid,
        sharpe,
        passed,
        reasons or ([] if passed else ["THRESHOLD_FAILED:sharpe"]),
        fitness,
    ).model_dump(mode="json")
    st["research_decision"] = decision
    st["optimization_report"] = report
    return st


class _FakeAgent:
    """Minimal strategist stand-in; counts calls."""

    client = object()

    def __init__(self, decision: SynthesisReflectionDecision | None = None) -> None:
        self.decision = decision
        self.calls = 0

    def reflect_and_decide_strategy(self, *args: Any, **kwargs: Any) -> Any:
        self.calls += 1
        if self.decision is None:
            raise AssertionError("strategist must not be called")
        return self.decision

    def refine_with_strategic_directive(self, *args: Any, **kwargs: Any) -> list[Any]:
        return []


def test_failing_candidate_with_promote_never_ends_or_submits() -> None:
    state = _state("c1", sharpe=0.5, passed=False, decision="PROMOTE", fitness=0.3)
    route = _route_after_research_decision(state)
    assert route not in {"submit_preflight", "persist_memory", END}
    assert route == "expression_agent"


def test_llm_promote_on_failing_candidate_is_downgraded() -> None:
    state = _state("c1", sharpe=0.5, passed=False, fitness=0.3)
    agent = _FakeAgent(
        SynthesisReflectionDecision(
            economic_diagnosis="looks great",
            chosen_decision=StrategicDecisionType.PROMOTE,
            target_candidate_id="c1",
        )
    )
    out = _research_decision_impl(state, alpha_agent=agent)  # type: ignore[arg-type]
    assert agent.calls == 1
    assert out.get("research_decision") != "PROMOTE"
    assert out.get("research_decision_reason") != "STRATEGIST_CHOSE_PROMOTE"
    merged: GraphState = {**state, **out}
    assert _route_after_research_decision(merged) != "submit_preflight"


def test_passed_candidate_short_circuits_without_strategist() -> None:
    state = _state("c2", sharpe=1.6, passed=True)
    agent = _FakeAgent(None)
    out = _research_decision_impl(state, alpha_agent=agent)  # type: ignore[arg-type]
    assert agent.calls == 0
    assert out["research_decision"] == "PROMOTE"
    assert out["research_decision_reason"] == "PASSED_ROUTE_TO_OPTIMIZER"
    assert _route_after_research_decision({**state, **out}) == "optimize_agent"


def test_near_pass_short_circuits_without_strategist() -> None:
    state = _state("c3", sharpe=1.2, passed=False, fitness=0.9)
    agent = _FakeAgent(None)
    out = _research_decision_impl(state, alpha_agent=agent)  # type: ignore[arg-type]
    assert agent.calls == 0
    assert out["research_decision"] is None
    assert out["research_decision_reason"] == "NEAR_PASS_ROUTE_TO_OPTIMIZER"
    assert _route_after_research_decision({**state, **out}) == "optimize_agent"


def test_passed_and_already_optimized_routes_to_robustness() -> None:
    state = _state(
        "c4",
        sharpe=1.6,
        passed=True,
        decision="PROMOTE",
        report={"candidate_id": "c4", "optimized_candidate_ids": ["c4"]},
    )
    assert _route_after_research_decision(state) == "robustness_agent"


def test_manager_promote_alpha_goes_through_robustness() -> None:
    state = _state("c5", sharpe=1.6, passed=True)
    state["research_allocation"] = {"action": "PROMOTE_ALPHA"}  # type: ignore[typeddict-item]
    state["research_decision"] = None
    state["evaluation"] = None
    state["simulation"] = None
    assert _route_after_manager(state) == "robustness_agent"


def test_optimizer_improved_but_failing_goes_to_persist() -> None:
    state = _state(
        "c6",
        sharpe=1.7,
        passed=False,
        reasons=["WQ_CHECK_FAILED:CONCENTRATED_WEIGHT"],
        report={"candidate_id": "c6", "improved": True},
    )
    assert _route_after_optimize(state) == "persist_memory"


def test_optimizer_best_candidate_passed_goes_to_robustness() -> None:
    state = _state("c6-opt-1", sharpe=1.7, passed=True, report={"improved": True})
    assert _route_after_optimize(state) == "robustness_agent"


def test_optimization_result_dump_marks_candidate_optimized() -> None:
    initial = _cand("c7")
    best = _cand("c7-opt-1")
    result = OptimizationResult(
        initial_candidate=initial,
        initial_metrics={"sharpe": 1.2},
        initial_score=1.0,
        best_candidate=best,
        best_metrics={"sharpe": 1.3},
        best_score=1.1,
        improved=True,
        iterations_run=1,
    )
    report = result.model_dump(mode="json")
    for cid in ("c7", "c7-opt-1"):
        state = _state(cid, sharpe=1.2, passed=False, fitness=0.9, report=report)
        assert _route_after_research_decision(state) != "optimize_agent"


def test_pnl_shortcut_no_longer_makes_low_sharpe_near_pass() -> None:
    # PnL of $2M used to push Sharpe 0.65 into the optimizer route.
    state = _state("c8", sharpe=0.65, passed=False, fitness=0.6)
    assert _route_after_research_decision(state) != "optimize_agent"


def test_promoted_batch_member_gets_its_own_evaluation() -> None:
    cands = [_cand("b1"), _cand("b2")]
    st = initial_state(
        candidate=cands[0],
        candidate_batch=cands,
        workflow_mode="autonomous",
        run_id="run-batch",
    )
    st["experiments"] = [
        CandidateExperiment(
            candidate=c,
            simulation=_sim(c.candidate_id, 1.5),
            evaluation=_eval(c.candidate_id, 1.5, True),
        ).model_dump(mode="json")
        for c in cands
    ]
    st["evaluation"] = _eval("b1", 0.4, False).model_dump(mode="json")
    st["simulation"] = _sim("b1", 0.4).model_dump(mode="json")
    agent = _FakeAgent(
        SynthesisReflectionDecision(
            economic_diagnosis="b2 is the strongest",
            chosen_decision=StrategicDecisionType.PROMOTE,
            target_candidate_id="b2",
            batch_dispositions=[
                CandidateBatchDisposition(
                    candidate_id="b2", disposition=CandidateDispositionType.PROMOTE
                ),
                CandidateBatchDisposition(
                    candidate_id="b1", disposition=CandidateDispositionType.PROMOTE
                ),
            ],
        )
    )
    out = _research_decision_impl(st, alpha_agent=agent)  # type: ignore[arg-type]
    assert out["research_decision"] == "PROMOTE"
    assert out["candidate_id"] == "b2"
    assert out["evaluation"]["candidate_id"] == "b2"
    assert out["evaluation"]["passed"] is True
    assert out["simulation"]["candidate_id"] == "b2"
    assert [q["candidate_id"] for q in out["candidate_queue"]] == ["b1"]


def test_backlog_restore_after_harvest_routes_to_research_decision() -> None:
    done = _cand("done")
    waiting = _cand("waiting")
    st = initial_state(candidate=done, workflow_mode="autonomous", run_id="run-backlog")
    st["experiments"] = [
        CandidateExperiment(
            candidate=c,
            simulation=_sim(c.candidate_id, 1.5),
            evaluation=_eval(c.candidate_id, 1.5, True),
        ).model_dump(mode="json")
        for c in (done, waiting)
    ]
    st["candidate_queue"] = [waiting.model_dump(mode="json")]
    st["status"] = RunStatus.COMPLETED_WITHOUT_SUBMISSION.value
    st["simulation"] = _sim("done", 1.5).model_dump(mode="json")
    st["evaluation"] = _eval("done", 1.5, True).model_dump(mode="json")
    st["audit_events"] = [
        {
            "event_id": "evt-1",
            "run_id": "run-backlog",
            "node": "submit_preflight",
            "event_type": "SUBMISSION_BLOCKED",
            "payload": {"reason": "POLICY_DISABLED"},
            "occurred_at": "2026-01-01T00:00:00Z",
        }
    ]
    out = _persist_memory(None)(st)
    assert out["status"] == RunStatus.RUNNING.value
    assert out["candidate_id"] == "waiting"
    assert out["evaluation"]["candidate_id"] == "waiting"
    assert out["simulation"]["candidate_id"] == "waiting"
    assert out["candidate_queue"] == []
    assert out["research_decision"] is None
    assert out["research_decision_reason"] == "RESTORED_PASSED_BACKLOG"
    assert out["submission"] is None
    assert any(
        e["event_type"] == "PASSED_BACKLOG_RESTORED" for e in out["audit_events"]
    )
    assert _route_after_persist({**st, **out}) == "research_decision"


def test_promote_does_not_end_while_passed_backlog_waits() -> None:
    done = _cand("done")
    waiting = _cand("waiting")
    st = initial_state(
        candidate=done, workflow_mode="autonomous", run_id="run-backlog2"
    )
    st["experiments"] = [
        CandidateExperiment(
            candidate=waiting,
            simulation=_sim("waiting", 1.5),
            evaluation=_eval("waiting", 1.5, True),
        ).model_dump(mode="json")
    ]
    st["candidate_queue"] = [waiting.model_dump(mode="json")]
    st["research_decision"] = "PROMOTE"
    assert _route_after_persist(st) != END


def test_unpassed_promote_with_queued_candidate_keeps_running_after_persist() -> None:
    """PROMOTE downgraded to CONTINUE by the decision router must not end the run."""
    st: GraphState = initial_state(workflow_mode="autonomous")
    st["status"] = RunStatus.RUNNING.value
    st["research_decision"] = "PROMOTE"
    st["next_candidate_queued"] = True

    assert _route_after_research_decision(st) == "persist_memory"
    assert _route_after_persist(st) == "static_validate"


def test_promote_without_queue_or_backlog_still_ends_after_persist() -> None:
    st: GraphState = initial_state(workflow_mode="autonomous")
    st["status"] = RunStatus.RUNNING.value
    st["research_decision"] = "PROMOTE"

    assert _route_after_persist(st) == END


def test_dedupe_route_stops_on_completed_without_submission() -> None:
    from brain_research.graph.nodes.persistence_nodes import _route_after_dedupe

    st: GraphState = initial_state(
        workflow_mode="autonomous", candidate=_cand("c-term")
    )
    st["status"] = RunStatus.COMPLETED_WITHOUT_SUBMISSION.value

    assert _route_after_dedupe(st) == "persist_memory"
