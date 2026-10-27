"""Harvest loop continuation, optimizer gating and harvest-after-eligibility."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any
from unittest.mock import MagicMock

from brain_research.application import routing_policy
from brain_research.application.optimizer import OptimizationResult
from brain_research.application.service import AutonomousRunService
from brain_research.config import Settings, load_settings
from brain_research.domain.models import (
    AlphaCandidate,
    CandidateEvaluation,
    CandidateSimulation,
)
from brain_research.domain.models_core import (
    AuditEvent,
    ExecutionMode,
    PolicySnapshot,
    RunStatus,
)
from brain_research.domain.models_execution import SubmissionRecord
from brain_research.domain.readiness import (
    CandidateReadiness,
    CandidateReadinessDecision,
)
from brain_research.domain.run_state import GraphStateModel, initial_state
from brain_research.graph.nodes.decision_promotion import (
    _make_submit_preflight_node,
    _optimize_agent,
)

# --------------------------------------------------------------------------- loop


def _blocked(run_id: str, iteration_id: str, reason: str) -> GraphStateModel:
    event = AuditEvent(
        event_id=f"evt-{iteration_id}",
        run_id=run_id,
        node="any",
        event_type="SUBMISSION_BLOCKED",
        payload={"reason": reason},
        occurred_at=datetime.now(timezone.utc),
    )
    return GraphStateModel(
        run_id=run_id,
        iteration_id=iteration_id,
        status=RunStatus.BLOCKED,
        audit_events=[event],
    )


def _run_loop(tmp_path, monkeypatch, outcomes, **settings_kwargs):
    service = AutonomousRunService(
        Settings(
            database_url=f"sqlite:///{tmp_path / 'loop.db'}",
            research_loop_enabled=True,
            research_max_iterations=len(outcomes),
            **settings_kwargs,
        )
    )
    calls: list[str] = []

    def fake_run_once(*, run_id, iteration_id, **kwargs):
        calls.append(iteration_id)
        outcome = outcomes[len(calls) - 1]
        if outcome == "COMPLETED":
            return GraphStateModel(
                run_id=run_id, iteration_id=iteration_id, status=RunStatus.COMPLETED
            )
        return _blocked(run_id, iteration_id, outcome)

    monkeypatch.setattr(service, "run_once", fake_run_once)
    try:
        service.run_loop(run_id="run-audit", max_iterations=len(outcomes))
    finally:
        service.close()
    return calls


def test_run_loop_continues_after_soft_blocked_cycle(tmp_path, monkeypatch):
    calls = _run_loop(
        tmp_path,
        monkeypatch,
        ["KNOWN_SELF_CORRELATION_PRECHECK", "COMPLETED", "NO_VALID_CANDIDATE"],
    )
    assert calls == ["iteration-1", "iteration-2", "iteration-3"]


def test_run_loop_stops_after_hard_blocked_cycle(tmp_path, monkeypatch):
    calls = _run_loop(
        tmp_path,
        monkeypatch,
        ["NO_VALID_CANDIDATE", "DAILY_QUOTA_EXHAUSTED", "COMPLETED"],
    )
    assert calls == ["iteration-1", "iteration-2"]


def test_run_loop_stops_after_n_consecutive_soft_blocks(tmp_path, monkeypatch):
    calls = _run_loop(
        tmp_path,
        monkeypatch,
        ["NO_VALID_CANDIDATE"] * 6,
        research_max_consecutive_soft_blocks=3,
    )
    assert calls == ["iteration-1", "iteration-2", "iteration-3"]


def test_soft_block_counter_resets_on_non_blocked_cycle(tmp_path, monkeypatch):
    calls = _run_loop(
        tmp_path,
        monkeypatch,
        ["NO_VALID_CANDIDATE", "NO_VALID_CANDIDATE", "COMPLETED"]
        + ["NO_VALID_CANDIDATE", "NO_VALID_CANDIDATE", "COMPLETED"],
        research_max_consecutive_soft_blocks=3,
    )
    assert len(calls) == 6


# ----------------------------------------------------------------------- optimizer


def _candidate(cid: str = "cand-one") -> AlphaCandidate:
    return AlphaCandidate(
        candidate_id=cid, expression="rank(close)", fingerprint=f"fp-{cid}"
    )


def _sim(cid: str, sharpe: float, pnl: float = 5_000_000.0) -> CandidateSimulation:
    return CandidateSimulation(
        operation_key=f"op-{cid}",
        candidate_id=cid,
        execution_mode=ExecutionMode.SIMULATED,
        status="SUCCEEDED",
        metrics={"sharpe": sharpe, "fitness": 0.9, "turnover": 0.2, "pnl": pnl},
    )


def _evaluation(cid: str, sharpe: float, passed: bool) -> CandidateEvaluation:
    return CandidateEvaluation(
        candidate_id=cid,
        policy_version="eval-v1",
        passed=passed,
        scorecard={"sharpe": sharpe, "fitness": 0.9},
    )


class _StubEngine:
    modeler = object()

    def __init__(self, result: OptimizationResult | None = None) -> None:
        self.result = result
        self.calls = 0

    def optimize(self, **kwargs: Any) -> OptimizationResult:
        self.calls += 1
        assert self.result is not None
        return self.result


def _state(cand, sim, ev) -> GraphStateModel:
    state = GraphStateModel.from_state(initial_state(run_id="run-audit"))
    state.candidate = cand
    state.simulation = sim
    state.evaluation = ev
    return state


def test_low_sharpe_high_pnl_candidate_is_not_optimized_and_marked() -> None:
    cand = _candidate()
    state = _state(
        cand, _sim(cand.candidate_id, 0.65), _evaluation(cand.candidate_id, 0.65, False)
    )
    engine = _StubEngine()
    node = _optimize_agent(MagicMock(), optimizer_engine=engine)

    output = node(state.to_state())

    assert engine.calls == 0
    report = output["optimization_report"]
    assert report["candidate_id"] == cand.candidate_id
    assert report["optimized_candidate_ids"] == [cand.candidate_id]
    assert report["improved"] is False
    assert report["termination_reason"] == "SKIPPED_NOT_VIABLE"
    merged = GraphStateModel.from_state({**state.to_state(), **output})
    assert routing_policy.candidate_already_optimized(merged)


def _opt_result(initial: AlphaCandidate, best: AlphaCandidate, passed: bool, **kw):
    return OptimizationResult(
        initial_candidate=initial,
        initial_metrics={"sharpe": 1.2},
        initial_score=1.0,
        best_candidate=best,
        best_metrics={"sharpe": 1.4},
        best_score=1.5,
        best_simulation=_sim(best.candidate_id, 1.4),
        best_evaluation=_evaluation(best.candidate_id, 1.4, passed),
        improved=True,
        iterations_run=1,
        simulations_run=2,
        history=[
            {"step": 0, "candidate_id": initial.candidate_id},
            {"step": 1, "candidate_id": "cand-one-opt-a"},
            {"step": 1, "candidate_id": best.candidate_id},
        ],
        **kw,
    )


def test_optimizer_report_lists_input_best_and_variant_ids() -> None:
    cand = _candidate()
    best = _candidate("cand-one-opt-b")
    state = _state(
        cand, _sim(cand.candidate_id, 1.2), _evaluation(cand.candidate_id, 1.2, True)
    )
    node = _optimize_agent(
        MagicMock(), optimizer_engine=_StubEngine(_opt_result(cand, best, True))
    )

    output = node(state.to_state())

    report = output["optimization_report"]
    assert report["candidate_id"] == cand.candidate_id
    assert {cand.candidate_id, best.candidate_id, "cand-one-opt-a"} <= set(
        report["optimized_candidate_ids"]
    )
    assert output["status"] == RunStatus.RUNNING.value


def test_optimizer_keeps_preevaluated_passed_backlog_in_queue() -> None:
    cand = _candidate()
    backlog = _candidate("cand-backlog")
    other = _candidate("cand-other")
    state = _state(
        cand, _sim(cand.candidate_id, 1.2), _evaluation(cand.candidate_id, 1.2, True)
    )
    from brain_research.domain.models import CandidateExperiment

    state.experiments = [
        CandidateExperiment(
            candidate=backlog,
            simulation=_sim(backlog.candidate_id, 1.5),
            evaluation=_evaluation(backlog.candidate_id, 1.5, True),
        )
    ]
    state.candidate_queue = [backlog, other]
    node = _optimize_agent(
        MagicMock(), optimizer_engine=_StubEngine(_opt_result(cand, cand, True))
    )

    output = node(state.to_state())

    queued = [q["candidate_id"] for q in output["candidate_queue"]]
    assert queued == ["cand-backlog"]


def test_optimizer_deadline_with_passed_best_keeps_running() -> None:
    cand = _candidate()
    best = _candidate("cand-one-opt-b")
    state = _state(
        cand, _sim(cand.candidate_id, 1.2), _evaluation(cand.candidate_id, 1.2, False)
    )
    result = _opt_result(cand, best, True, deadline_exceeded=True)
    node = _optimize_agent(MagicMock(), optimizer_engine=_StubEngine(result))

    output = node(state.to_state())

    assert output["status"] == RunStatus.RUNNING.value
    assert not output.get("terminal_summary")
    assert output["candidate_id"] == best.candidate_id


def test_optimizer_deadline_with_failed_best_completes_without_submission() -> None:
    cand = _candidate()
    best = _candidate("cand-one-opt-b")
    state = _state(
        cand, _sim(cand.candidate_id, 1.2), _evaluation(cand.candidate_id, 1.2, False)
    )
    result = _opt_result(cand, best, False, deadline_exceeded=True)
    node = _optimize_agent(MagicMock(), optimizer_engine=_StubEngine(result))

    output = node(state.to_state())

    assert output["status"] == RunStatus.COMPLETED_WITHOUT_SUBMISSION.value


# ---------------------------------------------------------------------- preflight


def _preflight_state(
    *, passed: bool, readiness: CandidateReadinessDecision | None, settings=None
) -> dict[str, Any]:
    state = GraphStateModel.from_state(initial_state(run_id="run-harvest-audit"))
    state.policy = PolicySnapshot(
        version="t", submit_contract_verified=True, autonomous_submit_enabled=False
    )
    cand = _candidate("cand-h")
    state.candidate = cand
    sim = _sim("cand-h", 2.0)
    if settings is not None:
        sim = sim.model_copy(update={"settings": settings})
    state.simulation = sim
    state.evaluation = _evaluation("cand-h", 2.0, passed)
    state.candidate_readiness = readiness
    state.simulation_settings = {"universe": "TOP3000"}
    return state.to_state()


def test_preflight_does_not_harvest_without_readiness_or_failed_evaluation() -> None:
    store = MagicMock()
    node = _make_submit_preflight_node(submission_store=store)

    output = node(_preflight_state(passed=False, readiness=None))

    assert output["status"] == RunStatus.BLOCKED.value
    store.create_pending.assert_not_called()


def test_preflight_harvests_eligible_candidate_with_simulation_settings() -> None:
    store = MagicMock()
    store.create_pending.return_value = (MagicMock(), True)
    readiness = CandidateReadinessDecision(
        candidate_id="cand-h",
        readiness=CandidateReadiness.ELIGIBLE_FOR_SUBMIT,
        promising_for_exploration=True,
        qualified_for_promotion=True,
        eligible_for_submit=True,
        reasons=["OK"],
    )
    node = _make_submit_preflight_node(submission_store=store)

    output = node(
        _preflight_state(
            passed=True, readiness=readiness, settings={"universe": "TOP1000"}
        )
    )

    assert output["status"] == RunStatus.COMPLETED_WITHOUT_SUBMISSION.value
    record = store.create_pending.call_args[0][0]
    assert isinstance(record, SubmissionRecord)
    assert record.settings == {"universe": "TOP1000"}


def test_settings_expose_loop_and_screening_defaults() -> None:
    settings = load_settings()
    assert settings.research_max_consecutive_soft_blocks >= 1
    assert settings.research_enable_screening in (True, False)
