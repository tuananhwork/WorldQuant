"""A research cycle ends after its experiment cap so routing can adapt between cycles."""

from __future__ import annotations

from langgraph.graph import END

from brain_research.domain.models import AlphaCandidate, CandidateExperiment
from brain_research.domain.models_core import PolicySnapshot, RunLimits, RunStatus
from brain_research.domain.run_state import GraphStateModel
from brain_research.graph.nodes.persistence_routes import _route_after_persist


def _state(done: int, cycle_cap: int | None) -> dict:  # type: ignore[type-arg]
    experiments = [
        CandidateExperiment(
            candidate=AlphaCandidate(
                candidate_id=f"cand-{i}",
                expression="rank(close)",
                fingerprint=f"fp-{i}",
            )
        )
        for i in range(done)
    ]
    return GraphStateModel(
        run_id="run-cycle-cap",
        status=RunStatus.RUNNING,
        experiments=experiments,
        policy=PolicySnapshot(
            version="policy-cycle-cap",
            limits=RunLimits(max_iterations=100, max_cycle_experiments=cycle_cap),
        ),
    ).to_state()


def test_cycle_ends_once_its_experiment_cap_is_reached() -> None:
    assert _route_after_persist(_state(done=5, cycle_cap=5)) == END  # type: ignore[arg-type]


def test_cycle_continues_below_its_cap() -> None:
    assert _route_after_persist(_state(done=4, cycle_cap=5)) != END  # type: ignore[arg-type]


def test_cycle_is_uncapped_when_no_limit_is_configured() -> None:
    assert _route_after_persist(_state(done=40, cycle_cap=None)) != END  # type: ignore[arg-type]
