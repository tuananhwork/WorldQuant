"""Tests for the bounded autonomous worker loop."""

from __future__ import annotations

import pytest

from brain_research.application.worker import AutonomousWorker
from brain_research.config import Settings
from brain_research.domain.models_core import RunStatus
from brain_research.domain.run_state import GraphStateModel


class FakeStop:
    def __init__(self) -> None:
        self.active = False

    def is_set(self) -> bool:
        return self.active


class FakeService:
    def __init__(self, *, enabled: bool = True) -> None:
        self.settings = Settings(
            research_loop_enabled=enabled,
            research_worker_interval_seconds=5,
        )
        self.stop = FakeStop()
        self.calls = 0
        self.run_ids: list[str | None] = []

    def run_loop(
        self,
        *,
        source_uris: list[str] | None = None,
        run_id: str | None = None,
        max_iterations: int | None = None,
    ) -> list[GraphStateModel]:
        del source_uris, max_iterations
        self.calls += 1
        self.run_ids.append(run_id)
        return [
            GraphStateModel(
                run_id=run_id or "run-worker-test",
                status=(RunStatus.COMPLETED if self.calls == 1 else RunStatus.BLOCKED),
            )
        ]

    def close(self) -> None:
        pass

    def record_worker_failure(self, *, run_id: str, error_code: str) -> GraphStateModel:
        return GraphStateModel(
            run_id=run_id,
            status=RunStatus.FAILED,
            current_node="worker",
            errors=[error_code],
        )


def test_worker_continues_after_completed_cycle_and_stops_on_terminal_error():
    service = FakeService()
    sleeps: list[float] = []

    results = AutonomousWorker(service, sleep_fn=sleeps.append).run_forever()

    assert [result.status for result in results] == [
        RunStatus.COMPLETED,
        RunStatus.BLOCKED,
    ]
    assert service.calls == 2
    assert all(run_id and run_id.startswith("worker-") for run_id in service.run_ids)
    assert sleeps == [5]


def test_worker_honors_emergency_stop_and_max_cycles():
    service = FakeService()
    sleeps: list[float] = []
    worker = AutonomousWorker(service, sleep_fn=sleeps.append)

    results = worker.run_forever(max_cycles=1)

    assert len(results) == 1
    assert service.calls == 1
    assert sleeps == []

    service.stop.active = True
    assert worker.run_forever(max_cycles=1) == []
    assert service.calls == 1


def test_worker_requires_loop_policy():
    with pytest.raises(RuntimeError, match="loop is disabled"):
        AutonomousWorker(FakeService(enabled=False)).run_forever(max_cycles=1)


def test_worker_retries_transient_failures_with_bounded_backoff():
    service = FakeService()
    service.settings = Settings(
        research_loop_enabled=True,
        research_worker_interval_seconds=5,
        research_worker_max_failures=3,
        research_worker_backoff_seconds=7,
    )
    calls = 0

    def flaky_run_loop(**kwargs):
        nonlocal calls
        calls += 1
        if calls < 3:
            raise RuntimeError("transient failure")
        return [
            GraphStateModel(
                run_id=kwargs.get("run_id") or "run-worker-test",
                status=RunStatus.COMPLETED,
            )
        ]

    service.run_loop = flaky_run_loop
    sleeps: list[float] = []
    results = AutonomousWorker(service, sleep_fn=sleeps.append).run_forever(
        max_cycles=3
    )

    assert [result.status for result in results] == [
        RunStatus.FAILED,
        RunStatus.FAILED,
        RunStatus.COMPLETED,
    ]
    assert calls == 3
    assert sleeps == [7, 14]


def test_worker_circuit_breaker_stops_after_repeated_failures():
    service = FakeService()

    def broken_run_loop(**_kwargs):
        raise RuntimeError("persistent failure")

    service.run_loop = broken_run_loop
    sleeps: list[float] = []
    results = AutonomousWorker(service, sleep_fn=sleeps.append).run_forever()

    assert len(results) == 3
    assert all(result.status == RunStatus.FAILED for result in results)
    assert sleeps == [30, 60]
