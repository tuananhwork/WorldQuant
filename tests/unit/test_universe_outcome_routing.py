"""Universe routing prefers profiles whose simulations have cleared every WQ check."""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from brain_research.application.planner import select_optimal_universe
from brain_research.application.universe_outcomes import profile_outcomes
from brain_research.persistence.models import Base, CandidateRecord, SimulationRecord

MATRIX = [
    {"region": "USA", "universe": "TOP3000", "decay": "10"},
    {"region": "USA", "universe": "TOP1000", "decay": "10"},
    {"region": "USA", "universe": "TOP200", "decay": "10"},
]


def test_profile_with_clean_simulations_beats_profiles_that_never_cleared_checks() -> (
    None
):
    outcomes = {"TOP3000|10": (100, 20), "TOP1000|10": (100, 0), "TOP200|10": (60, 0)}

    for step in range(6):
        chosen = select_optimal_universe(
            MATRIX, [], "least_crowded", step_index=step, outcomes=outcomes
        )
        assert chosen["universe"] == "TOP3000"


def test_crowding_does_not_override_observed_feasibility() -> None:
    submitted = [{"settings": {"universe": "TOP3000"}} for _ in range(50)]
    outcomes = {"TOP3000|10": (100, 20), "TOP1000|10": (100, 0), "TOP200|10": (60, 0)}

    chosen = select_optimal_universe(
        MATRIX, submitted, "least_crowded", step_index=0, outcomes=outcomes
    )

    assert chosen["universe"] == "TOP3000"


def test_untried_profile_does_not_displace_a_proven_one() -> None:
    outcomes = {"TOP3000|10": (100, 20), "TOP1000|10": (100, 0)}

    for step in range(4):
        chosen = select_optimal_universe(
            MATRIX, [], "least_crowded", step_index=step, outcomes=outcomes
        )
        assert chosen["universe"] == "TOP3000"


def test_profiles_rotate_while_nothing_has_a_record() -> None:
    outcomes = {"TOP3000|10": (0, 0), "TOP1000|10": (0, 0), "TOP200|10": (0, 0)}

    picked = [
        select_optimal_universe(
            MATRIX, [], "least_crowded", step_index=i, outcomes=outcomes
        )["universe"]
        for i in range(3)
    ]

    assert picked == ["TOP3000", "TOP1000", "TOP200"]


def test_without_outcomes_routing_rotates_as_before() -> None:
    picked = [
        select_optimal_universe(MATRIX, [], "least_crowded", step_index=i)["universe"]
        for i in range(3)
    ]

    assert picked == ["TOP3000", "TOP1000", "TOP200"]


def _add(
    session: Session, idx: int, universe: str, checks: list[dict[str, str]]
) -> None:
    cid = f"cand-{idx}"
    session.add(
        CandidateRecord(
            candidate_id=cid,
            run_id="run-1",
            iteration_id="iter-1",
            expression="rank(close)",
            fingerprint=f"fp-{idx}",
            status="EVALUATED",
            created_at=datetime.now(UTC),
        )
    )
    session.flush()
    session.add(
        SimulationRecord(
            simulation_id=f"sim-{idx}",
            candidate_id=cid,
            operation_key=f"op-{idx}",
            execution_mode="REAL",
            status="SUCCEEDED",
            settings={"universe": universe, "decay": "10"},
            metrics={},
            result_json={"checks": checks},
            observed_at=datetime.now(UTC),
        )
    )


def test_profile_outcomes_count_simulations_with_every_check_passing() -> None:
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        _add(session, 1, "TOP3000", [{"name": "LOW_SHARPE", "result": "PASS"}])
        _add(session, 2, "TOP3000", [{"name": "LOW_SHARPE", "result": "FAIL"}])
        _add(session, 3, "TOP200", [{"name": "CONCENTRATED_WEIGHT", "result": "FAIL"}])
        session.commit()

    assert profile_outcomes(engine) == {"TOP3000|10": (2, 1), "TOP200|10": (1, 0)}
