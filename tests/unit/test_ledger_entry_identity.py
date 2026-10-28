"""An experiment is recorded once in the ledger, however many iterations re-persist it."""

from __future__ import annotations

from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session

from brain_research.domain.ledger import LedgerEntry, LedgerEventType, ledger_entry_id
from brain_research.persistence.models import Base, LedgerRecord
from brain_research.persistence.runtime import DomainStateRepository


def _entry(run_id: str, experiment_id: str) -> LedgerEntry:
    return LedgerEntry(
        entry_id=ledger_entry_id(run_id, experiment_id),
        run_id=run_id,
        event_type=LedgerEventType.SIMULATION_COMPLETED,
        candidate_id=f"cand-{experiment_id}",
    )


def test_entry_id_is_stable_per_experiment_and_distinct_across_experiments() -> None:
    assert ledger_entry_id("run-1", "exp-a") == ledger_entry_id("run-1", "exp-a")
    assert ledger_entry_id("run-1", "exp-a") != ledger_entry_id("run-1", "exp-b")
    assert ledger_entry_id("run-1", "exp-a") != ledger_entry_id("run-2", "exp-a")
    assert len(ledger_entry_id("r" * 120, "e" * 120)) <= 128


def test_re_persisting_experiments_in_later_iterations_adds_no_rows() -> None:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    repo = DomainStateRepository(engine)

    # Iteration 1 persists two experiments; iteration 2 re-persists them plus a new one.
    repo.save_ledger_entries([_entry("run-1", "exp-a"), _entry("run-1", "exp-b")])
    repo.save_ledger_entries(
        [_entry("run-1", "exp-a"), _entry("run-1", "exp-b"), _entry("run-1", "exp-c")]
    )

    with Session(engine) as session:
        rows = session.scalar(select(func.count()).select_from(LedgerRecord))
    assert rows == 3
