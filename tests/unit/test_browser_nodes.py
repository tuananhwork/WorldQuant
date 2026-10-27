"""Unit tests for simulation browser nodes and pause lifecycle handling."""

from __future__ import annotations

from unittest.mock import MagicMock

from brain_research.domain.models import AlphaCandidate
from brain_research.domain.models_core import (
    CandidateStatus,
    ExecutionMode,
    ExternalOperationStatus,
    RunStatus,
)
from brain_research.domain.models_execution import SimulationResult
from brain_research.domain.run_state import GraphStateModel
from brain_research.graph.nodes.simulation_nodes import (
    _browser_simulate,
    _screening_simulate,
)
from brain_research.persistence.runtime import RunPausedError


def test_browser_simulate_clears_simulation_and_sets_paused_on_run_paused_error():
    """AC: When RunPausedError occurs in _browser_simulate, simulation and simulation_batch

    are cleared (None and []), and status and graph_status are set to PAUSED.
    """
    mock_browser = MagicMock()
    mock_browser.simulate_batch.side_effect = RunPausedError("Pause signal detected")

    cand = AlphaCandidate(
        candidate_id="cand-paused-1",
        expression="rank(close)",
        fingerprint="fp-paused-1",
        status=CandidateStatus.STATIC_VALID,
    )
    old_sim = SimulationResult(
        operation_key="op-old",
        candidate_id="cand-paused-1",
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.REAL,
    )
    state = GraphStateModel(
        run_id="run-paused-test",
        iteration_id="iter-1",
        candidate=cand,
        simulation=old_sim,
        simulation_batch=[old_sim],
        status=RunStatus.RUNNING,
    ).to_state()

    node_func = _browser_simulate(mock_browser)
    output_state = node_func(state)

    assert output_state.get("simulation") is None
    assert output_state.get("simulation_batch") == []
    assert output_state.get("status") == RunStatus.PAUSED.value
    assert output_state.get("graph_status") == RunStatus.PAUSED.value


def test_screening_simulate_clears_simulation_and_sets_paused_on_run_paused_error():
    """When RunPausedError occurs in _screening_simulate, status is set to PAUSED."""
    mock_browser = MagicMock()
    mock_browser.simulate.side_effect = RunPausedError("Pause signal detected")

    cand = AlphaCandidate(
        candidate_id="cand-paused-2",
        expression="rank(close)",
        fingerprint="fp-paused-2",
        status=CandidateStatus.STATIC_VALID,
    )
    state = GraphStateModel(
        run_id="run-paused-test-2",
        iteration_id="iter-1",
        candidate=cand,
        status=RunStatus.RUNNING,
    ).to_state()

    node_func = _screening_simulate(mock_browser)
    output_state = node_func(state)

    assert output_state.get("simulation") is None
    assert output_state.get("simulation_batch") == []
    assert output_state.get("status") == RunStatus.PAUSED.value
    assert output_state.get("graph_status") == RunStatus.PAUSED.value
