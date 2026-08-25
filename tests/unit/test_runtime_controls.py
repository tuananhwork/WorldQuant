"""Unit tests for shared runtime controls and content-addressed evidence."""

from __future__ import annotations

from datetime import datetime, timezone

import pytest
from sqlalchemy import create_engine

from brain_research.application.artifacts import ArtifactPolicyError, FileArtifactStore
from brain_research.persistence.models import Base
from brain_research.persistence.runtime import (
    EmergencyStop,
    EmergencyStopError,
    PauseControl,
    QuotaExceededError,
    QuotaGuard,
    RunLeaseManager,
    RunPausedError,
)


def test_quota_guard_is_atomic_and_bounded():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    guard = QuotaGuard(
        engine,
        now=datetime(2026, 8, 25, tzinfo=timezone.utc),
    )

    assert guard.reserve(counter_key="simulations", limit=2) == 1
    assert guard.reserve(counter_key="simulations", limit=2) == 2
    with pytest.raises(QuotaExceededError):
        guard.reserve(counter_key="simulations", limit=2)
    engine.dispose()


def test_run_lease_prevents_other_owner_until_release():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    leases = RunLeaseManager(engine)

    assert leases.acquire(run_id="run", owner_id="worker-a")
    assert not leases.acquire(run_id="run", owner_id="worker-b")
    leases.release(run_id="run", owner_id="worker-a")
    assert leases.acquire(run_id="run", owner_id="worker-b")
    engine.dispose()


def test_emergency_stop_blocks_external_work(tmp_path):
    stop = EmergencyStop(tmp_path / "stop")
    stop.set()
    assert stop.is_set()
    with pytest.raises(EmergencyStopError):
        stop.assert_clear()
    stop.clear()
    stop.assert_clear()


def test_pause_control_is_resumable(tmp_path):
    pause = PauseControl(tmp_path / "pause")
    pause.set()
    assert pause.is_set()
    with pytest.raises(RunPausedError):
        pause.assert_clear()
    pause.clear()
    pause.assert_clear()


def test_artifact_store_is_content_addressed_and_rejects_secret_fields(tmp_path):
    store = FileArtifactStore(tmp_path / "artifacts")
    reference = store.put_json({"metric": 1.0})

    assert store.read(reference) == b'{"metric":1.0}'
    with pytest.raises(ArtifactPolicyError):
        store.put_json({"api_key": "never-store"})
