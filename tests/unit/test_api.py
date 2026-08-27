"""Unit tests for the local control plane."""

from __future__ import annotations

from fastapi.testclient import TestClient

import brain_research.api as api_module
from brain_research.api import create_app
from brain_research.config import Settings
from brain_research.domain.models import RunStatus
from brain_research.graph.state import GraphStateModel


def test_api_health_readiness_and_emergency_stop(tmp_path):
    settings = Settings(
        database_url=f"sqlite:///{tmp_path / 'api.db'}",
        emergency_stop_path=tmp_path / "stop",
    )
    client = TestClient(create_app(settings))

    assert client.get("/healthz").json() == {"status": "ok"}
    assert client.get("/readyz").json()["status"] == "ready"
    assert client.post("/control/emergency-stop").json() == {"active": True}
    assert client.get("/readyz").json()["emergency_stop"] is True
    assert client.delete("/control/emergency-stop").json() == {"active": False}

    assert client.post("/control/pause").json() == {"paused": True}
    assert client.get("/readyz").json()["paused"] is True
    assert client.delete("/control/pause").json() == {"paused": False}


def test_api_policy_approval_requires_explicit_confirmation(tmp_path):
    settings = Settings(
        database_url=f"sqlite:///{tmp_path / 'api.db'}",
        policy_approval_path=tmp_path / "policy-approved",
    )
    client = TestClient(create_app(settings))

    assert client.post("/control/policy-approval", json={}).status_code == 400
    assert not settings.policy_approval_path.exists()
    assert client.post("/control/policy-approval", json={"confirm": True}).json() == {
        "approved": True
    }
    assert settings.policy_approval_path.exists()


def test_api_returns_not_found_for_unknown_run(tmp_path):
    settings = Settings(database_url=f"sqlite:///{tmp_path / 'api.db'}")
    client = TestClient(create_app(settings))

    assert client.get("/runs/missing").status_code == 404
    assert client.get("/runs").json() == {"runs": []}
    assert client.get("/runs/missing/queue").status_code == 404


def test_api_starts_bounded_run_and_loop(monkeypatch, tmp_path):
    class FakeService:
        def __init__(self, _settings):
            pass

        def run_once(self, **_kwargs):
            return GraphStateModel(
                run_id="api-run",
                status=RunStatus.BLOCKED,
                current_node="persist_memory",
            )

        def run_loop(self, **_kwargs):
            return [
                GraphStateModel(
                    run_id="api-loop",
                    iteration_id="iteration-1",
                    status=RunStatus.BLOCKED,
                    current_node="persist_memory",
                )
            ]

        def close(self):
            pass

    monkeypatch.setattr(api_module, "AutonomousRunService", FakeService)
    settings = Settings(database_url=f"sqlite:///{tmp_path / 'api.db'}")
    client = TestClient(create_app(settings))

    single = client.post("/runs", json={})
    assert single.status_code == 200
    assert single.json() == {
        "run_id": "api-run",
        "status": "BLOCKED",
        "current_node": "persist_memory",
    }

    loop = client.post(
        "/runs",
        json={"loop": True, "run_id": "api-loop", "max_iterations": 1},
    )
    assert loop.status_code == 200
    assert loop.json() == {
        "run_id": "api-loop",
        "iterations": [
            {
                "iteration_id": "iteration-1",
                "status": "BLOCKED",
                "current_node": "persist_memory",
            }
        ],
    }
