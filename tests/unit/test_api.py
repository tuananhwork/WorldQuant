"""Unit tests for the local control plane."""

from __future__ import annotations

from fastapi.testclient import TestClient

from brain_research.api import create_app
from brain_research.config import Settings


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


def test_api_returns_not_found_for_unknown_run(tmp_path):
    settings = Settings(database_url=f"sqlite:///{tmp_path / 'api.db'}")
    client = TestClient(create_app(settings))

    assert client.get("/runs/missing").status_code == 404
    assert client.get("/runs").json() == {"runs": []}
    assert client.get("/runs/missing/queue").status_code == 404
