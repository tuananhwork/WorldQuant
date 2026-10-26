"""Integration and concurrency tests for QuotaGuard on PostgreSQL and SQLite.

These tests verify:
1. Concurrent reservation bounds on PostgreSQL.
2. Row creation race handling (initial INSERT race on non-existent quota rows).
3. Process-level concurrent creation race via multiprocessing.
4. SQLite concurrency semantics and atomic reservations.
5. QuotaGuard input validation and edge cases.

PostgreSQL tests skip cleanly if TEST_DATABASE_URL or DATABASE_URL is not set
to a reachable PostgreSQL instance, ensuring the default test suite does not
depend on external services.
"""

from __future__ import annotations

import concurrent.futures
import multiprocessing as mp
import os
from datetime import datetime, timezone
from typing import Iterator

import pytest
from sqlalchemy import Engine, create_engine, select, text
from sqlalchemy.orm import Session

from brain_research.persistence.models import Base, QuotaCounterRecord
from brain_research.persistence.runtime import QuotaExceededError, QuotaGuard
from brain_research.persistence.runtime_support import initialize_database


def _get_postgres_engine() -> Engine | None:
    db_url = os.environ.get("TEST_DATABASE_URL") or os.environ.get("DATABASE_URL")
    if not db_url or not db_url.startswith(("postgresql", "postgres")):
        return None
    try:
        engine = create_engine(
            db_url, connect_args={"connect_timeout": 3}, pool_pre_ping=True
        )
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        return engine
    except Exception:
        return None


@pytest.fixture
def pg_engine() -> Iterator[Engine]:
    engine = _get_postgres_engine()
    if engine is None:
        pytest.skip(
            "PostgreSQL not configured/unreachable via TEST_DATABASE_URL/DATABASE_URL"
        )
    with engine.begin() as conn:
        Base.metadata.create_all(conn)
    yield engine
    engine.dispose()


def test_postgres_quotaguard_concurrent_reservation(pg_engine: Engine):
    """Verify concurrent thread reservations on PostgreSQL respect daily limit."""
    counter_key = f"pg_concurrent_{os.urandom(4).hex()}"
    limit = 5
    now = datetime(2026, 8, 25, 12, 0, tzinfo=timezone.utc)

    def worker(_: int) -> tuple[str, int | None]:
        guard = QuotaGuard(pg_engine, now=now)
        try:
            val = guard.reserve(counter_key=counter_key, limit=limit, amount=1)
            return ("ok", val)
        except QuotaExceededError:
            return ("exceeded", None)

    with concurrent.futures.ThreadPoolExecutor(max_workers=20) as executor:
        futures = [executor.submit(worker, i) for i in range(20)]
        results = [f.result() for f in futures]

    oks = [r for r in results if r[0] == "ok"]
    exceeded = [r for r in results if r[0] == "exceeded"]

    assert len(oks) == limit
    assert len(exceeded) == 15
    assert sorted([r[1] for r in oks]) == list(range(1, limit + 1))

    guard = QuotaGuard(pg_engine, now=now)
    assert guard.simulations_used_today(counter_key) == limit


def test_postgres_quotaguard_row_creation_race(pg_engine: Engine):
    """Simulate a row creation race where two sessions query before row insertion."""
    counter_key = f"pg_race_{os.urandom(4).hex()}"
    now = datetime(2026, 8, 25, 12, 0, tzinfo=timezone.utc)
    day = "2026-08-25"

    session1 = Session(pg_engine)
    session1.begin()
    row1 = session1.execute(
        select(QuotaCounterRecord)
        .where(QuotaCounterRecord.counter_key == counter_key)
        .where(QuotaCounterRecord.quota_day == day)
        .with_for_update()
    ).scalar_one_or_none()
    assert row1 is None

    session2 = Session(pg_engine)
    session2.begin()
    row2 = session2.execute(
        select(QuotaCounterRecord)
        .where(QuotaCounterRecord.counter_key == counter_key)
        .where(QuotaCounterRecord.quota_day == day)
        .with_for_update()
    ).scalar_one_or_none()
    assert row2 is None

    # session1 inserts first reservation directly
    session1.add(
        QuotaCounterRecord(
            counter_key=counter_key,
            quota_day=day,
            used=1,
            updated_at=now,
        )
    )
    session1.commit()

    # QuotaGuard on session2's engine should handle the race via retry
    guard2 = QuotaGuard(pg_engine, now=now)
    used = guard2.reserve(counter_key=counter_key, limit=5, amount=1)

    session1.close()
    session2.close()

    assert used == 2
    assert guard2.simulations_used_today(counter_key) == 2


def _mp_worker(
    pg_url: str,
    counter_key: str,
    limit: int,
    return_dict: dict[int, tuple[str, int | str | None]],
):
    engine = create_engine(pg_url)
    guard = QuotaGuard(engine, now=datetime(2026, 8, 25, 12, 0, tzinfo=timezone.utc))
    try:
        val = guard.reserve(counter_key=counter_key, limit=limit, amount=1)
        return_dict[os.getpid()] = ("ok", val)
    except QuotaExceededError as e:
        return_dict[os.getpid()] = ("exceeded", str(e))
    except Exception as e:
        return_dict[os.getpid()] = ("error", f"{type(e).__name__}: {e}")
    finally:
        engine.dispose()


def test_postgres_quotaguard_multiprocessing_race(pg_engine: Engine):
    """Verify multi-process race condition on row creation on PostgreSQL."""
    counter_key = f"pg_mp_{os.urandom(4).hex()}"
    limit = 5
    pg_url = pg_engine.url.render_as_string(hide_password=False)

    manager = mp.Manager()
    return_dict = manager.dict()
    processes = [
        mp.Process(target=_mp_worker, args=(pg_url, counter_key, limit, return_dict))
        for _ in range(10)
    ]

    for p in processes:
        p.start()
    for p in processes:
        p.join()

    results = list(return_dict.values())
    errors = [r for r in results if r[0] == "error"]
    oks = [r for r in results if r[0] == "ok"]
    exceeded = [r for r in results if r[0] == "exceeded"]

    assert errors == [], f"Unexpected worker errors: {errors}"
    assert len(oks) == limit
    assert len(exceeded) == 5
    assert sorted([r[1] for r in oks]) == list(range(1, limit + 1))


def test_sqlite_quotaguard_concurrency_and_row_creation_race(tmp_path):
    """Verify SQLite concurrency and row creation race behavior with QuotaGuard."""
    db_path = tmp_path / "sqlite_quota.db"
    engine = create_engine(f"sqlite:///{db_path}", connect_args={"timeout": 15})
    initialize_database(engine)

    counter_key = "sqlite_concurrent"
    limit = 5
    now = datetime(2026, 8, 25, 12, 0, tzinfo=timezone.utc)

    def worker(_: int) -> tuple[str, int | None]:
        guard = QuotaGuard(engine, now=now)
        try:
            val = guard.reserve(counter_key=counter_key, limit=limit, amount=1)
            return ("ok", val)
        except QuotaExceededError:
            return ("exceeded", None)

    with concurrent.futures.ThreadPoolExecutor(max_workers=15) as executor:
        futures = [executor.submit(worker, i) for i in range(15)]
        results = [f.result() for f in futures]

    oks = [r for r in results if r[0] == "ok"]
    exceeded = [r for r in results if r[0] == "exceeded"]

    assert len(oks) == limit
    assert len(exceeded) == 10
    assert sorted([r[1] for r in oks]) == list(range(1, limit + 1))

    guard = QuotaGuard(engine, now=now)
    assert guard.simulations_used_today(counter_key) == limit
    engine.dispose()


def test_quotaguard_validation_and_boundary_conditions():
    """Verify input validation, zero/negative limits, and independent counter keys."""
    engine = create_engine("sqlite:///:memory:")
    initialize_database(engine)

    now1 = datetime(2026, 8, 25, 10, 0, tzinfo=timezone.utc)
    now2 = datetime(2026, 8, 26, 10, 0, tzinfo=timezone.utc)

    guard1 = QuotaGuard(engine, now=now1)
    guard2 = QuotaGuard(engine, now=now2)

    # Invalid limits and amounts
    with pytest.raises(QuotaExceededError, match="quota disabled: disabled_key"):
        guard1.reserve(counter_key="disabled_key", limit=0)

    with pytest.raises(QuotaExceededError, match="quota disabled: negative_key"):
        guard1.reserve(counter_key="negative_key", limit=-5)

    with pytest.raises(ValueError, match="quota amount must be positive"):
        guard1.reserve(counter_key="key", limit=5, amount=0)

    with pytest.raises(ValueError, match="quota amount must be positive"):
        guard1.reserve(counter_key="key", limit=5, amount=-1)

    # Independent keys
    assert guard1.reserve(counter_key="key_a", limit=2) == 1
    assert guard1.reserve(counter_key="key_b", limit=2) == 1
    assert guard1.simulations_used_today("key_a") == 1
    assert guard1.simulations_used_today("key_b") == 1
    assert guard1.simulations_used_today("missing_key") == 0

    # Day boundary independence
    assert guard1.reserve(counter_key="day_test", limit=2) == 1
    assert guard2.reserve(counter_key="day_test", limit=2) == 1
    assert guard1.simulations_used_today("day_test") == 1
    assert guard2.simulations_used_today("day_test") == 1

    engine.dispose()
