"""The research snapshot preserves results outside the git-ignored database."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy.orm import Session

from brain_research.application.research_snapshot import build_research_snapshot
from brain_research.config import Settings
from brain_research.persistence.models import (
    CandidateRecord,
    EvaluationRecord,
    RunRecord,
    SimulationRecord,
    SubmissionOperationRecord,
)
from brain_research.persistence.runtime_support import (
    create_runtime_engine,
    initialize_database,
)

NOW = datetime(2026, 10, 27, tzinfo=UTC)


def _engine(tmp_path: Path):
    settings = Settings(database_url=f"sqlite:///{tmp_path / 'snap.db'}")
    engine = create_runtime_engine(settings)
    initialize_database(engine)
    return engine


def _seed(engine) -> None:
    with Session(engine) as s:
        s.add(
            RunRecord(
                run_id="run-1",
                status="COMPLETED",
                policy_version="p",
                state_json={"secret": "x"},
                created_at=NOW,
                updated_at=NOW,
            )
        )
        for cid, expr, sharpe, passed in (
            ("cand-a", "rank(close)", 1.75, True),
            ("cand-b", "rank(volume)", -0.2, False),
        ):
            s.add(
                CandidateRecord(
                    candidate_id=cid,
                    run_id="run-1",
                    iteration_id="it-1",
                    expression=expr,
                    fingerprint=f"fp-{cid}",
                    status="GENERATED",
                    lineage=[],
                    created_at=NOW,
                )
            )
            s.add(
                SimulationRecord(
                    simulation_id=f"sim-{cid}",
                    candidate_id=cid,
                    operation_key=f"op-{cid}",
                    execution_mode="REAL",
                    status="SUCCEEDED",
                    settings={"decay": "10", "neutralization": "SUBINDUSTRY"},
                    metrics={"sharpe": sharpe, "fitness": sharpe / 2},
                    evidence_refs=[],
                    result_json={"cookie": "do-not-export"},
                    observed_at=NOW,
                )
            )
            s.add(
                EvaluationRecord(
                    evaluation_id=f"ev-{cid}",
                    candidate_id=cid,
                    policy_version="p",
                    passed=passed,
                    scorecard={
                        "sharpe": sharpe,
                        "fitness": sharpe / 2,
                        **({"self_correlation": 0.45} if passed else {}),
                    },
                    rejection_reasons=[] if passed else ["LOW_SHARPE"],
                    created_at=NOW,
                )
            )
        s.add(
            SubmissionOperationRecord(
                operation_key="sub-a",
                candidate_id="cand-a",
                candidate_fingerprint="fp-cand-a",
                request_hash="h",
                status="PENDING",
                external_id="alpha-a",
                evidence_refs=[],
                alpha_id="alpha-a",
                stage="HARVESTED",
                sharpe=1.75,
                fitness=0.875,
                turnover=0.09,
                returns=0.08,
                expression="rank(close)",
                checks_json=[
                    {"name": "SELF_CORRELATION", "result": "PASS", "value": 0.45}
                ],
                self_correlation=0.45,
                settings_json={"decay": "10"},
                raw_payload={"token": "do-not-export"},
                pnl_series=[1.0, 2.0],
                created_at=NOW,
                updated_at=NOW,
            )
        )
        s.commit()


def test_snapshot_joins_candidates_with_simulation_and_evaluation(
    tmp_path: Path,
) -> None:
    engine = _engine(tmp_path)
    _seed(engine)

    snapshot = build_research_snapshot(engine)

    by_id = {row["candidate_id"]: row for row in snapshot["candidates"]}
    assert by_id["cand-a"]["expression"] == "rank(close)"
    assert by_id["cand-a"]["settings"]["decay"] == "10"
    assert by_id["cand-a"]["metrics"]["sharpe"] == 1.75
    assert by_id["cand-a"]["passed"] is True
    assert by_id["cand-a"]["self_correlation"] == 0.45
    assert by_id["cand-b"]["self_correlation"] is None
    assert by_id["cand-b"]["passed"] is False
    assert by_id["cand-b"]["rejection_reasons"] == ["LOW_SHARPE"]
    assert snapshot["totals"] == {
        "candidates": 2,
        "simulated": 2,
        "evaluated": 2,
        "passed": 1,
        "harvested": 1,
    }


def test_snapshot_keeps_harvested_alphas_with_platform_checks(tmp_path: Path) -> None:
    engine = _engine(tmp_path)
    _seed(engine)

    harvested = build_research_snapshot(engine)["harvested"]

    assert [h["alpha_id"] for h in harvested] == ["alpha-a"]
    assert harvested[0]["self_correlation"] == 0.45
    assert harvested[0]["checks"][0]["name"] == "SELF_CORRELATION"


def test_snapshot_never_exports_raw_payloads_or_state(tmp_path: Path) -> None:
    engine = _engine(tmp_path)
    _seed(engine)

    text = json.dumps(build_research_snapshot(engine))

    for forbidden in ("do-not-export", '"secret"', "pnl_series", "raw_payload"):
        assert forbidden not in text


def test_snapshot_includes_optimizer_variants_without_a_candidate_row(
    tmp_path: Path,
) -> None:
    engine = _engine(tmp_path)
    _seed(engine)
    with Session(engine) as s:
        s.add(
            SimulationRecord(
                simulation_id="sim-variant",
                candidate_id="cand-a-opt-variant",
                operation_key="op-variant",
                execution_mode="REAL",
                status="SUCCEEDED",
                settings={"decay": "12"},
                metrics={"sharpe": 0.9},
                evidence_refs=[],
                result_json={"expression": "rank(ts_mean(close, 5))"},
                observed_at=NOW,
            )
        )
        s.commit()

    snapshot = build_research_snapshot(engine)

    variant = next(
        r for r in snapshot["candidates"] if r["candidate_id"] == "cand-a-opt-variant"
    )
    assert variant["expression"] == "rank(ts_mean(close, 5))"
    assert variant["metrics"]["sharpe"] == 0.9
    assert variant["passed"] is None
    assert snapshot["totals"]["simulated"] == 3


def test_snapshot_rows_carry_hypothesis_and_creation_time_for_chain_analysis(
    tmp_path: Path,
) -> None:
    engine = _engine(tmp_path)
    _seed(engine)
    with Session(engine) as s:
        cand = s.get(CandidateRecord, "cand-a")
        assert cand is not None
        cand.lineage = ["pkt-1", "hyp-777", "alpha-generation-v2"]
        s.commit()

    by_id = {
        r["candidate_id"]: r for r in build_research_snapshot(engine)["candidates"]
    }

    assert by_id["cand-a"]["hypothesis_id"] == "hyp-777"
    assert by_id["cand-a"]["created_at"].startswith("2026-10-27")
    assert by_id["cand-b"]["hypothesis_id"] is None
