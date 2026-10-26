"""Unit tests verifying submitted alpha hydration into ResearchMemory and exact correlation detection."""

from datetime import datetime, timezone

import pytest
from sqlalchemy import create_engine

from brain_research.domain.memory import (
    ResearchMemory,
)
from brain_research.domain.models_core import SubmissionStatus
from brain_research.persistence.models import Base
from brain_research.persistence.submissions import SqlAlchemySubmissionStore


@pytest.fixture
def memory_db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    return engine


def test_exact_match_returns_one_even_with_low_stored_correlation():
    """Verify that an exact expression match returns (True, 1.0, corr_id)

    even if max_correlation was recorded as low (e.g. 0.50).
    """
    memory = ResearchMemory()
    expr = "rank(close)"
    memory.record_actual_correlation(
        expression=expr,
        max_correlation=0.50,
        correlated_alpha_id="alpha_low_corr",
    )

    # With threshold = 0.70, old code failed because 0.50 < 0.70.
    # Fixed code recognizes identity match and returns (True, 1.0, "alpha_low_corr").
    is_corr, max_corr, corr_id = memory.is_known_correlated(expr, threshold=0.70)
    assert is_corr is True
    assert max_corr == 1.0
    assert corr_id == "alpha_low_corr"


def test_ast_normalized_exact_match():
    """Verify that normalized expressions match as identity."""
    memory = ResearchMemory()
    expr = "group_neutralize(ts_decay_linear(rank(close), 5), subindustry)"
    memory.record_actual_correlation(
        expression=expr,
        max_correlation=0.65,
        correlated_alpha_id="alpha_norm_test",
    )

    # Query with whitespace differences that normalize to the same AST
    query_expr = (
        "  group_neutralize( ts_decay_linear( rank( close ) , 5 ) , subindustry ) "
    )
    is_corr, max_corr, corr_id = memory.is_known_correlated(query_expr, threshold=0.70)
    assert is_corr is True
    assert max_corr == 1.0
    assert corr_id == "alpha_norm_test"


def test_list_submitted_hydrates_known_os_daily_pnl(memory_db):
    """Verify that list_submitted includes records from known_os_daily_pnl alongside submission_operations."""
    from sqlalchemy.orm import Session

    from brain_research.persistence.models import (
        KnownOsDailyPnlRecord,
        SubmissionOperationRecord,
    )

    # 1. Insert 1 record into submission_operations
    with Session(memory_db) as session, session.begin():
        session.add(
            SubmissionOperationRecord(
                operation_key="op-sub-local-1",
                candidate_id="cand-local-1",
                candidate_fingerprint="fp-local-1",
                request_hash="req-local-1",
                status="SUCCEEDED",
                alpha_id="alpha_local_1",
                expression="rank(close)",
                created_at=datetime.now(timezone.utc),
                updated_at=datetime.now(timezone.utc),
            )
        )
        # 2. Insert 2 records into known_os_daily_pnl (one unique, one sharing alpha_id)
        now = datetime.now(timezone.utc)
        session.add(
            KnownOsDailyPnlRecord(
                alpha_id="alpha_local_1",  # duplicate, should be deduplicated
                expression="rank(close)",
                sharpe=1.8,
                fitness=1.2,
                daily_pnl_json={"2026-01-01": 100.0, "2026-01-02": 150.0},
                updated_at=now,
            )
        )
        session.add(
            KnownOsDailyPnlRecord(
                alpha_id="alpha_os_synced_2",
                expression="group_neutralize(rank(volume), subindustry)",
                sharpe=2.1,
                fitness=1.5,
                turnover=0.15,
                returns=0.08,
                region="USA",
                universe="TOP3000",
                daily_pnl_json={"2026-01-01": 200.0, "2026-01-02": 250.0},
                updated_at=now,
            )
        )

    store = SqlAlchemySubmissionStore(memory_db)
    submitted_list = store.list_submitted()

    # Should have exactly 2 records (alpha_local_1 and alpha_os_synced_2)
    assert len(submitted_list) == 2
    aids = {r.alpha_id for r in submitted_list}
    assert "alpha_local_1" in aids
    assert "alpha_os_synced_2" in aids

    os_rec = next(r for r in submitted_list if r.alpha_id == "alpha_os_synced_2")
    assert os_rec.expression == "group_neutralize(rank(volume), subindustry)"
    assert os_rec.sharpe == 2.1
    assert os_rec.stage == "OS"
    assert os_rec.status == SubmissionStatus.SUCCEEDED
    assert len(os_rec.pnl_series) == 2
