"""Unit tests for workflow state machine, routing, and run loop lifecycle controls."""

from __future__ import annotations

from unittest.mock import MagicMock

from brain_research.application.service import AutonomousRunService
from brain_research.config import Settings
from brain_research.domain.models import AlphaCandidate
from brain_research.domain.models_core import (
    CandidateStatus,
    ExecutionMode,
    ExternalOperationStatus,
    RunStatus,
)
from brain_research.domain.models_execution import SimulationResult
from brain_research.domain.run_state import GraphStateModel
from brain_research.graph.nodes.simulation_nodes import _route_after_simulation
from brain_research.persistence.runtime import PauseControl


def test_route_after_simulation_routes_to_persist_memory_when_paused_in_current_status():
    """State status PAUSED in GraphStateModel routes directly to persist_memory."""
    cand = AlphaCandidate(
        candidate_id="cand-1",
        expression="rank(close)",
        fingerprint="fp-1",
        status=CandidateStatus.STATIC_VALID,
    )
    sim = SimulationResult(
        operation_key="op-1",
        candidate_id="cand-1",
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.REAL,
    )
    state = GraphStateModel(
        run_id="run-test",
        iteration_id="iter-1",
        candidate=cand,
        simulation=sim,
        status=RunStatus.PAUSED,
    ).to_state()

    assert _route_after_simulation(state) == "persist_memory"


def test_route_after_simulation_routes_to_persist_memory_when_paused_in_dict_status():
    """State status PAUSED in raw state dict routes directly to persist_memory."""
    cand = AlphaCandidate(
        candidate_id="cand-1",
        expression="rank(close)",
        fingerprint="fp-1",
        status=CandidateStatus.STATIC_VALID,
    )
    sim = SimulationResult(
        operation_key="op-1",
        candidate_id="cand-1",
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.REAL,
    )
    state = GraphStateModel(
        run_id="run-test",
        iteration_id="iter-1",
        candidate=cand,
        simulation=sim,
    ).to_state()
    state["status"] = "PAUSED"

    assert _route_after_simulation(state) == "persist_memory"


def test_route_after_simulation_routes_to_evaluate_when_normal():
    """Normal succeeded simulation routes to evaluate."""
    cand = AlphaCandidate(
        candidate_id="cand-1",
        expression="rank(close)",
        fingerprint="fp-1",
        status=CandidateStatus.STATIC_VALID,
    )
    sim = SimulationResult(
        operation_key="op-1",
        candidate_id="cand-1",
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.REAL,
    )
    state = GraphStateModel(
        run_id="run-test",
        iteration_id="iter-1",
        candidate=cand,
        simulation=sim,
        status=RunStatus.RUNNING,
    ).to_state()

    assert _route_after_simulation(state) == "evaluate"


def test_run_loop_terminates_immediately_when_emergency_stop_active(
    tmp_path, monkeypatch
):
    """run_loop terminates at loop head when emergency stop is active."""
    settings = Settings(
        database_url=f"sqlite:///{tmp_path / 'test.db'}",
        emergency_stop_path=tmp_path / "stop.flag",
        pause_path=tmp_path / "pause.flag",
        research_loop_enabled=True,
        research_max_iterations=5,
    )
    service = AutonomousRunService(settings)
    service.stop.set()  # activate emergency stop

    run_once_mock = MagicMock()
    monkeypatch.setattr(service, "run_once", run_once_mock)

    try:
        results = service.run_loop(run_id="run-stop-test", max_iterations=3)
        assert len(results) == 0
        run_once_mock.assert_not_called()
    finally:
        service.close()


def test_run_loop_terminates_immediately_when_pause_control_active(
    tmp_path, monkeypatch
):
    """run_loop terminates at loop head when pause control is active."""
    pause_file = tmp_path / "pause.flag"
    settings = Settings(
        database_url=f"sqlite:///{tmp_path / 'test.db'}",
        emergency_stop_path=tmp_path / "stop.flag",
        pause_path=pause_file,
        research_loop_enabled=True,
        research_max_iterations=5,
    )
    pause_control = PauseControl(pause_file)
    pause_control.set()  # activate pause

    service = AutonomousRunService(settings)
    run_once_mock = MagicMock()
    monkeypatch.setattr(service, "run_once", run_once_mock)

    try:
        results = service.run_loop(run_id="run-pause-test", max_iterations=3)
        assert len(results) == 0
        run_once_mock.assert_not_called()
    finally:
        service.close()
