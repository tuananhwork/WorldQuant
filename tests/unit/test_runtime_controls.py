"""Unit tests for shared runtime controls and content-addressed evidence."""

from __future__ import annotations

from datetime import datetime, timezone

import pytest
from sqlalchemy import create_engine

from brain_research.application.artifacts import ArtifactPolicyError, FileArtifactStore
from brain_research.application.notifications import LocalNotificationSink
from brain_research.config import Settings
from brain_research.domain.evaluation import EvaluationPolicy, evaluate_simulation
from brain_research.domain.models import (
    AlphaCandidate,
    ExecutionMode,
    ExternalOperationStatus,
    RunStatus,
    SimulationResult,
)
from brain_research.persistence.models import Base
from brain_research.persistence.runtime import (
    EmergencyStop,
    EmergencyStopError,
    PauseControl,
    PolicyApproval,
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

def test_run_lease_renew_returns_true_for_owner_and_false_if_lost():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    leases = RunLeaseManager(engine)

    assert leases.acquire(run_id="run-renew", owner_id="worker-a", ttl_seconds=10)
    assert leases.renew(run_id="run-renew", owner_id="worker-a", ttl_seconds=20)
    assert not leases.renew(run_id="run-renew", owner_id="worker-b")
    assert not leases.renew(run_id="non-existent-run", owner_id="worker-a")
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


def test_policy_approval_requires_a_local_marker(tmp_path):
    approval = PolicyApproval(tmp_path / "policy-approved")

    assert approval.is_approved() is False
    approval.approve()
    assert approval.is_approved() is True
    assert oct((tmp_path / "policy-approved").stat().st_mode & 0o777) == "0o600"
    approval.clear()
    assert approval.is_approved() is False


def test_artifact_store_is_content_addressed_and_rejects_secret_fields(tmp_path):
    store = FileArtifactStore(tmp_path / "artifacts")
    reference = store.put_json({"metric": 1.0})

    assert store.read(reference) == b'{"metric":1.0}'
    with pytest.raises(ArtifactPolicyError):
        store.put_json({"api_key": "never-store"})


def test_local_notification_sink_writes_secret_free_jsonl(tmp_path):
    path = tmp_path / "notifications.jsonl"
    LocalNotificationSink(path).emit(
        run_id="run-notification",
        status="NEEDS_REVIEW",
        event_type="SUBMISSION_AUTH_REQUIRED",
        candidate_id="candidate-1",
    )

    line = path.read_text(encoding="utf-8").strip()
    assert '"run_id": "run-notification"' in line
    assert "password" not in line.lower()


def test_run_report_returns_none_for_unknown_run(tmp_path):
    from brain_research.persistence.runtime import (
        DomainStateRepository,
        create_runtime_engine,
        initialize_database,
    )

    engine = create_runtime_engine(
        Settings(database_url=f"sqlite:///{tmp_path / 'report.db'}")
    )
    initialize_database(engine)
    assert DomainStateRepository(engine).run_report("missing") is None
    engine.dispose()


def test_run_report_aggregates_durable_experiment_metrics(tmp_path):
    from brain_research.persistence.runtime import (
        DomainStateRepository,
        create_runtime_engine,
        initialize_database,
    )

    engine = create_runtime_engine(
        Settings(database_url=f"sqlite:///{tmp_path / 'report.db'}")
    )
    initialize_database(engine)
    repository = DomainStateRepository(engine)
    candidate = AlphaCandidate(
        candidate_id="candidate-report",
        expression="rank(close)",
        fingerprint="fingerprint-report",
    )
    repository.save_state(
        run_id="run-report",
        iteration_id="iteration-1",
        policy_version="policy-report",
        status=RunStatus.COMPLETED,
        state={},
    )
    repository.save_candidate(
        run_id="run-report", iteration_id="iteration-1", candidate=candidate
    )
    simulation = SimulationResult(
        operation_key="run-report:simulation",
        candidate_id=candidate.candidate_id,
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.REAL,
        settings={"region": "USA"},
        metrics={"sharpe": 1.2},
    )
    repository.save_simulation(
        simulation_id="simulation-report",
        candidate_id=candidate.candidate_id,
        operation_key=simulation.operation_key,
        result=simulation,
        settings=simulation.settings,
    )
    repository.save_evaluation(
        candidate_id=candidate.candidate_id,
        decision=evaluate_simulation(
            candidate_id=candidate.candidate_id,
            metrics=simulation.metrics,
            policy=EvaluationPolicy(version="evaluation-report"),
        ),
    )

    report = repository.run_report("run-report")

    assert report is not None
    assert report["simulations"] == {
        "attempts": 1,
        "succeeded": 1,
        "success_rate": 1.0,
    }
    assert report["evaluations"]["total"] == 1
    assert report["evaluations"]["passed"] == 1
    assert report["simulation_results"][0]["metric_sets"]["train"] == {"sharpe": 1.2}
    assert report["simulation_results"][0]["metric_sets"]["test"] == {"sharpe": 1.2}
    engine.dispose()


def test_run_report_scopes_repeated_iteration_labels_per_run(tmp_path):
    from brain_research.persistence.runtime import (
        DomainStateRepository,
        create_runtime_engine,
        initialize_database,
    )

    engine = create_runtime_engine(
        Settings(database_url=f"sqlite:///{tmp_path / 'iteration-scope.db'}")
    )
    initialize_database(engine)
    repository = DomainStateRepository(engine)
    for run_id in ("run-one", "run-two"):
        repository.save_state(
            run_id=run_id,
            iteration_id="iteration-1",
            policy_version="policy",
            status=RunStatus.BLOCKED,
            state={},
        )

    assert repository.run_report("run-one")["iterations"] == 1
    assert repository.run_report("run-two")["iterations"] == 1
    engine.dispose()
