"""Tests for bounded service iteration orchestration."""

from __future__ import annotations

import pytest

from brain_research.application.service import AutonomousRunService
from brain_research.config import Settings
from brain_research.domain.models import RunStatus
from brain_research.graph.state import GraphStateModel


def test_run_loop_stops_at_terminal_state(tmp_path, monkeypatch):
    service = AutonomousRunService(
        Settings(
            database_url=f"sqlite:///{tmp_path / 'loop.db'}",
            research_loop_enabled=True,
            research_max_iterations=5,
            wqb_simulation_matrix=[
                {
                    "region": "USA",
                    "universe": "TOP3000",
                    "delay": "1",
                    "instrumentType": "EQUITY",
                },
                {
                    "region": "EUR",
                    "universe": "TOP1000",
                    "delay": "1",
                    "instrumentType": "EQUITY",
                },
            ],
        )
    )
    calls: list[str] = []
    settings_seen: list[dict[str, str]] = []

    def fake_run_once(
        *, source_uris, run_id, iteration_id, simulation_settings, started_at
    ):
        calls.append(iteration_id)
        settings_seen.append(simulation_settings)
        return GraphStateModel(
            run_id=run_id or "run-loop",
            iteration_id=iteration_id,
            status=(
                RunStatus.COMPLETED
                if iteration_id == "iteration-1"
                else RunStatus.BLOCKED
            ),
        )

    monkeypatch.setattr(service, "run_once", fake_run_once)
    try:
        results = service.run_loop(run_id="run-loop", max_iterations=5)
    finally:
        service.close()

    assert [result.iteration_id for result in results] == [
        "iteration-1",
        "iteration-2",
    ]
    assert calls == ["iteration-1", "iteration-2"]
    assert settings_seen == [
        {
            "region": "USA",
            "universe": "TOP3000",
            "delay": "1",
            "instrumentType": "EQUITY",
        },
        {
            "region": "EUR",
            "universe": "TOP1000",
            "delay": "1",
            "instrumentType": "EQUITY",
        },
    ]


def test_run_loop_requires_explicit_policy(tmp_path):
    service = AutonomousRunService(
        Settings(
            database_url=f"sqlite:///{tmp_path / 'loop.db'}",
            research_loop_enabled=False,
        )
    )
    try:
        with pytest.raises(RuntimeError, match="loop is disabled"):
            service.run_loop()
    finally:
        service.close()
