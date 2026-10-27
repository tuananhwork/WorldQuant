"""Unit tests for orphaned experiment graceful loading, purging, and CLI pruning."""

from __future__ import annotations

import json
import logging
from datetime import timezone

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from brain_research.cli.parser import build_parser
from brain_research.domain.models_core import utc_now
from brain_research.persistence.models import (
    Base,
    CandidateRecord,
    ExperimentRecord,
    LedgerRecord,
    RunRecord,
)
from brain_research.persistence.runtime import (
    DomainStateRepository,
    SqlAlchemyRunRepository,
)


@pytest.fixture
def test_engine():
    """Create a SQLite in-memory engine with all tables created."""
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    return engine


def _seed_sample_data(engine):
    """Seed test data containing 1 valid experiment and 2 orphaned experiments."""
    now = utc_now().astimezone(timezone.utc)
    with Session(engine) as session:
        # 1. Run record
        run = RunRecord(
            run_id="run-test-01",
            policy_version="v1",
            status="RUNNING",
            state_json={},
            created_at=now,
            updated_at=now,
        )
        session.add(run)

        # 2. Valid candidate
        cand = CandidateRecord(
            candidate_id="cand-valid-01",
            run_id="run-test-01",
            iteration_id="iter-01",
            expression="rank(close)",
            fingerprint="fp-valid-01",
            status="SIMULATED",
            lineage=[],
            created_at=now,
        )
        session.add(cand)

        # 3. Valid experiment
        exp_valid = ExperimentRecord(
            experiment_id="exp-valid-01",
            run_id="run-test-01",
            hypothesis_id="hyp-01",
            candidate_id="cand-valid-01",
            parent_experiment_id=None,
            experiment_type="BASE",
            decision="ACCEPT",
            metrics={"sharpe": 1.5},
            rejection_reasons=[],
            analysis="Good alpha",
            category="MOMENTUM",
            created_at=now,
        )
        session.add(exp_valid)

        # 4. Valid ledger record
        led_valid = LedgerRecord(
            entry_id="led-valid-01",
            run_id="run-test-01",
            event_type="EXPERIMENT_RECORDED",
            timestamp=now,
            hypothesis_id="hyp-01",
            candidate_id="cand-valid-01",
            expression="rank(close)",
            fingerprint="fp-valid-01",
            universe="TOP3000",
            region="USA",
            delay="1",
            status="RECORDED",
            parameters={},
            metrics={"sharpe": 1.5},
            rejection_reasons=[],
            lineage=[],
            metadata_json={},
        )
        session.add(led_valid)

        # 5. Orphaned experiment 1 (candidate_id doesn't exist in candidates table)
        exp_orphan1 = ExperimentRecord(
            experiment_id="exp-orphan-01",
            run_id="run-test-01",
            hypothesis_id="hyp-01",
            candidate_id="cand-missing-01",
            parent_experiment_id=None,
            experiment_type="BASE",
            decision="REJECT",
            metrics={"sharpe": 0.2},
            rejection_reasons=["LOW_SHARPE"],
            analysis="Orphaned alpha 1",
            category="MOMENTUM",
            created_at=now,
        )
        session.add(exp_orphan1)

        # 6. Orphaned experiment 2
        exp_orphan2 = ExperimentRecord(
            experiment_id="exp-orphan-02",
            run_id="run-test-01",
            hypothesis_id="hyp-01",
            candidate_id="cand-missing-02",
            parent_experiment_id=None,
            experiment_type="BASE",
            decision="REJECT",
            metrics={"sharpe": -0.5},
            rejection_reasons=["NEGATIVE_SHARPE"],
            analysis="Orphaned alpha 2",
            category="REVERSAL",
            created_at=now,
        )
        session.add(exp_orphan2)

        # 7. Orphaned ledger record
        led_orphan = LedgerRecord(
            entry_id="led-orphan-01",
            run_id="run-test-01",
            event_type="EXPERIMENT_RECORDED",
            timestamp=now,
            hypothesis_id="hyp-01",
            candidate_id="cand-missing-01",
            expression="UNKNOWN",
            fingerprint="fp-cand-missing-01",
            universe="TOP3000",
            region="USA",
            delay="1",
            status="RECORDED",
            parameters={},
            metrics={},
            rejection_reasons=[],
            lineage=[],
            metadata_json={},
        )
        session.add(led_orphan)

        # 8. General ledger record without candidate_id
        led_general = LedgerRecord(
            entry_id="led-general-01",
            run_id="run-test-01",
            event_type="RUN_STARTED",
            timestamp=now,
            hypothesis_id=None,
            candidate_id=None,
            expression=None,
            fingerprint=None,
            universe="TOP3000",
            region="USA",
            delay="1",
            status="RECORDED",
            parameters={},
            metrics={},
            rejection_reasons=[],
            lineage=[],
            metadata_json={},
        )
        session.add(led_general)

        session.commit()


def test_load_research_memory_no_warnings_for_orphaned_candidates(test_engine, caplog):
    """load_research_memory() should not emit WARNING for missing candidate joins and should populate is_orphaned=True."""
    _seed_sample_data(test_engine)
    repo = DomainStateRepository(test_engine)

    with caplog.at_level(logging.DEBUG):
        memory_data = repo.load_research_memory()

    # Verify no WARNING logs emitted for missing candidate join
    warning_records = [
        rec
        for rec in caplog.records
        if rec.levelno >= logging.WARNING
        and "Missing candidate join" in rec.getMessage()
    ]
    assert len(warning_records) == 0, (
        f"Expected 0 warning logs, found: {warning_records}"
    )

    # Verify debug logs were emitted
    debug_records = [
        rec
        for rec in caplog.records
        if rec.levelno == logging.DEBUG and "Missing candidate join" in rec.getMessage()
    ]
    assert len(debug_records) == 2

    # Verify memory structure
    experiments = memory_data.get("experiments", [])
    assert len(experiments) == 3

    valid_exps = [e for e in experiments if e["experiment_id"] == "exp-valid-01"]
    assert len(valid_exps) == 1
    assert valid_exps[0]["candidate"]["is_orphaned"] is False
    assert valid_exps[0]["candidate"]["expression"] == "rank(close)"

    orphan_exps = [
        e
        for e in experiments
        if e["experiment_id"] in {"exp-orphan-01", "exp-orphan-02"}
    ]
    assert len(orphan_exps) == 2
    for oe in orphan_exps:
        assert oe["candidate"]["is_orphaned"] is True
        assert oe["candidate"]["expression"] == "UNKNOWN"
        assert oe["candidate"]["fingerprint"].startswith("fp-")


def test_purge_orphaned_experiments_deletes_only_orphans(test_engine):
    """purge_orphaned_experiments() should delete orphaned experiments and ledger entries while keeping valid ones."""
    _seed_sample_data(test_engine)
    repo = SqlAlchemyRunRepository(test_engine)

    # Purge orphaned records
    purged_count = repo.purge_orphaned_experiments()
    assert purged_count == 2

    # Second purge should return 0
    assert repo.purge_orphaned_experiments() == 0

    with Session(test_engine) as session:
        # Valid candidate still exists
        cand = session.scalar(
            select(CandidateRecord).where(
                CandidateRecord.candidate_id == "cand-valid-01"
            )
        )
        assert cand is not None

        # Valid experiment still exists
        exp = session.scalar(
            select(ExperimentRecord).where(
                ExperimentRecord.experiment_id == "exp-valid-01"
            )
        )
        assert exp is not None

        # Orphaned experiments are gone
        orphans = session.scalars(
            select(ExperimentRecord).where(
                ExperimentRecord.experiment_id.in_(["exp-orphan-01", "exp-orphan-02"])
            )
        ).all()
        assert len(orphans) == 0

        # Valid and general ledger records still exist
        ledgers = session.scalars(select(LedgerRecord)).all()
        ledger_ids = {entry.entry_id for entry in ledgers}
        assert "led-valid-01" in ledger_ids
        assert "led-general-01" in ledger_ids
        assert "led-orphan-01" not in ledger_ids


def test_prune_orphaned_experiments_cli_dry_run_and_confirm(
    test_engine, capsys, monkeypatch
):
    """CLI prune-orphaned-experiments works in both dry-run and --confirm modes."""
    _seed_sample_data(test_engine)

    # Mock load_settings and AutonomousRunService to use our test_engine
    from brain_research.config import Settings
    from brain_research.persistence.runtime import DomainStateRepository

    class DummyService:
        def __init__(self, settings=None):
            self.engine = test_engine
            self.repository = DomainStateRepository(test_engine)

        def close(self):
            pass

    monkeypatch.setattr(
        "brain_research.application.service.AutonomousRunService", DummyService
    )
    monkeypatch.setattr(
        "brain_research.cli.maintenance_commands.AutonomousRunService",
        DummyService,
        raising=False,
    )
    monkeypatch.setattr(
        "brain_research.cli.maintenance_commands.load_settings",
        lambda: Settings(database_url="sqlite:///:memory:"),
    )

    parser = build_parser()

    # 1. Dry-run mode (without --confirm)
    args_dry = parser.parse_args(["prune-orphaned-experiments"])
    ret_dry = args_dry.handler(args_dry)
    assert ret_dry == 0

    out_dry = capsys.readouterr().out
    dry_json = json.loads(out_dry)
    assert dry_json.get("dry_run") is True or "orphaned_experiments" in dry_json
    assert dry_json["orphaned_experiments"] == 2

    # Ensure records were NOT purged in dry-run
    with Session(test_engine) as session:
        orphan_count = len(
            session.scalars(
                select(ExperimentRecord).where(
                    ExperimentRecord.experiment_id.in_(
                        ["exp-orphan-01", "exp-orphan-02"]
                    )
                )
            ).all()
        )
        assert orphan_count == 2

    # 2. Confirm mode (with --confirm)
    args_confirm = parser.parse_args(["prune-orphaned-experiments", "--confirm"])
    ret_confirm = args_confirm.handler(args_confirm)
    assert ret_confirm == 0

    out_confirm = capsys.readouterr().out
    confirm_json = json.loads(out_confirm)
    assert confirm_json == {"purged_experiments": 2}

    # Ensure records were purged
    with Session(test_engine) as session:
        orphan_count = len(
            session.scalars(
                select(ExperimentRecord).where(
                    ExperimentRecord.experiment_id.in_(
                        ["exp-orphan-01", "exp-orphan-02"]
                    )
                )
            ).all()
        )
        assert orphan_count == 0
