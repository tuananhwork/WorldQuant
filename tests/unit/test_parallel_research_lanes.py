"""Research lanes run cycles concurrently; a process-wide gate caps in-flight simulations."""

from __future__ import annotations

import threading
import time

from brain_research.adapters.direct_api.adapter_support import SimulationSlotGate
from brain_research.application.service import AutonomousRunService
from brain_research.config import Settings
from brain_research.domain.models import AlphaCandidate
from brain_research.domain.models_core import RunStatus
from brain_research.domain.run_state import GraphStateModel


def _service(tmp_path, lanes: int) -> AutonomousRunService:  # type: ignore[no-untyped-def]
    return AutonomousRunService(
        Settings(
            database_url=f"sqlite:///{tmp_path / f'lanes-{lanes}.db'}",
            research_loop_enabled=True,
            research_max_iterations=2,
            research_parallel_lanes=lanes,
        )
    )


def _result(run_id: str, iteration_id: str) -> GraphStateModel:
    return GraphStateModel(
        run_id=run_id,
        iteration_id=iteration_id,
        status=RunStatus.COMPLETED_WITHOUT_SUBMISSION,
        candidate=AlphaCandidate(
            candidate_id=f"cand-{run_id}-{iteration_id}",
            expression="rank(close)",
            fingerprint=f"fp-{run_id}-{iteration_id}",
        ),
    )


def test_lanes_run_cycles_at_the_same_time_with_their_own_run_ids(
    tmp_path, monkeypatch
) -> None:
    service = _service(tmp_path, lanes=2)
    meeting = threading.Barrier(2, timeout=10)
    seen: list[tuple[str, str]] = []
    guard = threading.Lock()

    def fake_run_once(*, run_id, iteration_id, **kwargs):  # type: ignore[no-untyped-def]
        if iteration_id == "iteration-1":
            meeting.wait()  # only passes when both lanes are inside run_once together
        with guard:
            seen.append((run_id, iteration_id))
        return _result(run_id, iteration_id)

    monkeypatch.setattr(service, "run_once", fake_run_once)
    try:
        results = service.run_loop(run_id="run-lanes", max_iterations=2)
    finally:
        service.close()

    assert len(results) == 4
    run_ids = {run_id for run_id, _ in seen}
    assert len(run_ids) == 2 and all(r.startswith("run-lanes") for r in run_ids)
    assert sorted(it for _, it in seen) == ["iteration-1"] * 2 + ["iteration-2"] * 2


def test_a_single_lane_keeps_the_original_run_id(tmp_path, monkeypatch) -> None:
    service = _service(tmp_path, lanes=1)
    seen: list[str] = []

    def fake_run_once(*, run_id, iteration_id, **kwargs):  # type: ignore[no-untyped-def]
        seen.append(run_id)
        return _result(run_id, iteration_id)

    monkeypatch.setattr(service, "run_once", fake_run_once)
    try:
        service.run_loop(run_id="run-single", max_iterations=2)
    finally:
        service.close()

    assert seen == ["run-single", "run-single"]


def test_a_failing_lane_does_not_stop_the_others(tmp_path, monkeypatch) -> None:
    service = _service(tmp_path, lanes=2)
    finished: list[str] = []

    def fake_run_once(*, run_id, iteration_id, **kwargs):  # type: ignore[no-untyped-def]
        if run_id.endswith("lane0"):
            raise RuntimeError("lane 0 exploded")
        finished.append(iteration_id)
        return _result(run_id, iteration_id)

    monkeypatch.setattr(service, "run_once", fake_run_once)
    try:
        results = service.run_loop(run_id="run-lanes", max_iterations=2)
    finally:
        service.close()

    assert finished == ["iteration-1", "iteration-2"]
    assert len(results) == 2


def test_slot_gate_never_admits_more_than_its_limit() -> None:
    gate = SimulationSlotGate(limit=3)
    inside = 0
    peak = 0
    guard = threading.Lock()

    def work() -> None:
        nonlocal inside, peak
        with gate.slot():
            with guard:
                inside += 1
                peak = max(peak, inside)
            time.sleep(0.05)
            with guard:
                inside -= 1

    threads = [threading.Thread(target=work) for _ in range(12)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert peak == 3


def test_a_later_cycles_view_of_an_experiment_replaces_the_earlier_one(
    tmp_path, monkeypatch
) -> None:
    # run44: a passed alpha was harvested in a later cycle, but the loop kept the earlier,
    # unmarked copy of its experiment, so the next cycles promoted it again and again.
    from brain_research.domain.models import CandidateExperiment

    service = AutonomousRunService(
        Settings(
            database_url=f"sqlite:///{tmp_path / 'merge.db'}",
            research_loop_enabled=True,
            research_max_iterations=3,
            research_parallel_lanes=1,
        )
    )
    cand = AlphaCandidate(
        candidate_id="cand-x", expression="rank(close)", fingerprint="fp-x"
    )
    priors: list[list[CandidateExperiment]] = []

    def fake_run_once(*, run_id, iteration_id, prior_experiments=None, **kwargs):  # type: ignore[no-untyped-def]
        priors.append(list(prior_experiments or []))
        result = _result(run_id, iteration_id)
        disposition = "HARVESTED" if iteration_id == "iteration-2" else None
        result.experiments = [
            CandidateExperiment(candidate=cand, candidate_disposition=disposition)
        ]
        return result

    monkeypatch.setattr(service, "run_once", fake_run_once)
    try:
        service.run_loop(run_id="run-merge", max_iterations=3)
    finally:
        service.close()

    third_cycle_prior = priors[2]
    assert [e.candidate_disposition for e in third_cycle_prior] == ["HARVESTED"]


def test_a_timed_out_simulation_keeps_its_slot_for_the_hold_period() -> None:
    # run45: a local timeout released the slot while the platform kept running the
    # simulation, so the next POST hit CONCURRENT_SIMULATION_LIMIT_EXCEEDED (20x) and 429s.
    gate = SimulationSlotGate(limit=1)

    class _TimeoutError(Exception):
        pass

    try:
        with gate.slot(hold_on=(_TimeoutError,), hold_seconds=0.3):
            raise _TimeoutError()
    except _TimeoutError:
        pass

    assert (
        gate.try_acquire() is False
    )  # still held for the platform's running simulation
    time.sleep(0.5)
    assert gate.try_acquire() is True


def test_other_failures_release_the_slot_immediately() -> None:
    gate = SimulationSlotGate(limit=1)

    try:
        with gate.slot(hold_on=(TimeoutError,), hold_seconds=30):
            raise RuntimeError("platform rejected the request")
    except RuntimeError:
        pass

    assert gate.try_acquire() is True
