"""Optimizer trials become candidate rows next to their simulation rows."""

from __future__ import annotations

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from brain_research.persistence.models import Base, CandidateRecord
from brain_research.persistence.runtime import DomainStateRepository

TRIAL = {
    "candidate_id": "cand-parent-opt-s1v0",
    "expression": "group_neutralize(rank(ts_zscore(returns, 60)), subindustry)",
    "fingerprint": "fp-trial",
    "lineage": ["pkt-1", "cand-parent", "opt-s1"],
    "hypothesis_id": "hyp-1",
}


def test_trials_are_saved_once_with_their_lineage() -> None:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    repo = DomainStateRepository(engine)

    repo.save_optimizer_trials(run_id="run-1", iteration_id="it-1", trials=[TRIAL])
    repo.save_optimizer_trials(run_id="run-1", iteration_id="it-2", trials=[TRIAL])

    with Session(engine) as session:
        rows = session.scalars(select(CandidateRecord)).all()
    assert [(r.candidate_id, r.lineage) for r in rows] == [
        ("cand-parent-opt-s1v0", ["pkt-1", "cand-parent", "opt-s1"])
    ]


def test_malformed_trials_are_skipped() -> None:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    repo = DomainStateRepository(engine)

    repo.save_optimizer_trials(
        run_id="run-1", iteration_id="it-1", trials=[{"candidate_id": "x"}]
    )

    with Session(engine) as session:
        assert session.scalars(select(CandidateRecord)).all() == []
