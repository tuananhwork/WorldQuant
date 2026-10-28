"""Unit tests for checkpoint pruning and vacuuming."""

from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from pathlib import Path

import pytest

from brain_research.persistence.checkpoint import (
    prune_previous_run_checkpoints,
    prune_sqlite_checkpoints,
    sqlite_checkpointer,
)


@pytest.fixture
def sample_checkpoint_db(tmp_path: Path) -> Path:
    """Create a sample checkpoints.sqlite database with multiple threads."""
    db_file = tmp_path / "checkpoints.sqlite"
    with sqlite_checkpointer(str(db_file)) as saver:
        # Create worker thread with 5 checkpoints
        for i in range(5):
            saver.put(
                {
                    "configurable": {
                        "thread_id": "worker-123:iteration-1",
                        "checkpoint_ns": "",
                    }
                },
                {
                    "v": 1,
                    "id": f"cp-w-{i:03d}",
                    "ts": f"2026-08-01T10:0{i}:00+00:00",
                    "channel_values": {"step": i},
                },
                {"source": "loop", "step": i},
                {},
            )
            saver.put_writes(
                {
                    "configurable": {
                        "thread_id": "worker-123:iteration-1",
                        "checkpoint_ns": "",
                        "checkpoint_id": f"cp-w-{i:03d}",
                    }
                },
                [("step", i)],
                "task-1",
            )

        # Create old run thread with 4 checkpoints
        for i in range(4):
            saver.put(
                {
                    "configurable": {
                        "thread_id": "run-old:iteration-1",
                        "checkpoint_ns": "",
                    }
                },
                {
                    "v": 1,
                    "id": f"cp-o-{i:03d}",
                    "ts": f"2026-08-10T10:0{i}:00+00:00",
                    "channel_values": {"step": i},
                },
                {"source": "loop", "step": i},
                {},
            )
            saver.put_writes(
                {
                    "configurable": {
                        "thread_id": "run-old:iteration-1",
                        "checkpoint_ns": "",
                        "checkpoint_id": f"cp-o-{i:03d}",
                    }
                },
                [("step", i)],
                "task-1",
            )

        # Create active run thread with 3 checkpoints
        for i in range(3):
            saver.put(
                {
                    "configurable": {
                        "thread_id": "run-active:iteration-1",
                        "checkpoint_ns": "",
                    }
                },
                {
                    "v": 1,
                    "id": f"cp-a-{i:03d}",
                    "ts": f"2026-09-02T10:0{i}:00+00:00",
                    "channel_values": {"step": i},
                },
                {"source": "loop", "step": i},
                {},
            )
            saver.put_writes(
                {
                    "configurable": {
                        "thread_id": "run-active:iteration-1",
                        "checkpoint_ns": "",
                        "checkpoint_id": f"cp-a-{i:03d}",
                    }
                },
                [("step", i)],
                "task-1",
            )

    return db_file


def test_prune_worker_threads_only(sample_checkpoint_db: Path):
    result = prune_sqlite_checkpoints(
        sample_checkpoint_db,
        thread_prefixes=["worker-"],
        vacuum=True,
    )

    assert result.checkpoints_deleted == 5
    assert result.writes_deleted == 5
    assert result.threads_affected == ["worker-123:iteration-1"]
    assert result.total_checkpoints_after == 7  # 4 + 3
    assert result.vacuumed is True

    # Verify worker thread was completely deleted
    conn = sqlite3.connect(sample_checkpoint_db)
    remaining_threads = [
        r[0]
        for r in conn.execute("SELECT DISTINCT thread_id FROM checkpoints").fetchall()
    ]
    conn.close()
    assert "worker-123:iteration-1" not in remaining_threads
    assert "run-old:iteration-1" in remaining_threads
    assert "run-active:iteration-1" in remaining_threads


def test_prune_by_explicit_thread(sample_checkpoint_db: Path):
    result = prune_sqlite_checkpoints(
        sample_checkpoint_db,
        threads=["run-old:iteration-1"],
        vacuum=False,
    )

    assert result.checkpoints_deleted == 4
    assert result.writes_deleted == 4
    assert result.threads_affected == ["run-old:iteration-1"]
    assert result.total_checkpoints_after == 8  # 5 + 3


def test_prune_older_than_days(sample_checkpoint_db: Path):
    # Now is 2026-09-03
    ref_now = datetime(2026, 9, 3, 12, 0, 0, tzinfo=timezone.utc)
    # Older than 15 days should prune worker (Aug 1) and run-old (Aug 10), but keep run-active (Sep 2)
    result = prune_sqlite_checkpoints(
        sample_checkpoint_db,
        older_than_days=15,
        now=ref_now,
    )

    assert result.checkpoints_deleted == 9  # 5 + 4
    assert set(result.threads_affected) == {
        "worker-123:iteration-1",
        "run-old:iteration-1",
    }
    assert result.total_checkpoints_after == 3

    conn = sqlite3.connect(sample_checkpoint_db)
    remaining = [
        r[0]
        for r in conn.execute("SELECT DISTINCT thread_id FROM checkpoints").fetchall()
    ]
    conn.close()
    assert remaining == ["run-active:iteration-1"]


def test_prune_keep_last_n(sample_checkpoint_db: Path):
    # Keep only 2 latest checkpoints per thread across all threads
    result = prune_sqlite_checkpoints(
        sample_checkpoint_db,
        keep_last_n=2,
    )

    # worker had 5 -> delete 3
    # run-old had 4 -> delete 2
    # run-active had 3 -> delete 1
    # Total deleted = 3 + 2 + 1 = 6
    assert result.checkpoints_deleted == 6
    assert result.writes_deleted == 6
    assert result.total_checkpoints_after == 6  # 2 + 2 + 2

    # Verify latest checkpoint still exists
    with sqlite_checkpointer(str(sample_checkpoint_db)) as saver:
        tup = saver.get_tuple({"configurable": {"thread_id": "run-active:iteration-1"}})
        assert tup is not None
        assert tup.checkpoint["id"] == "cp-a-002"


def test_prune_dry_run(sample_checkpoint_db: Path):
    result = prune_sqlite_checkpoints(
        sample_checkpoint_db,
        thread_prefixes=["worker-"],
        dry_run=True,
    )

    assert result.dry_run is True
    assert result.checkpoints_deleted == 5
    assert result.writes_deleted == 5
    assert result.total_checkpoints_after == 7
    assert result.vacuumed is False

    # Ensure nothing was actually deleted in SQLite
    conn = sqlite3.connect(sample_checkpoint_db)
    cp_count = conn.execute("SELECT COUNT(*) FROM checkpoints").fetchone()[0]
    conn.close()
    assert cp_count == 12


def test_clean_orphan_writes(tmp_path: Path):
    db_file = tmp_path / "checkpoints.sqlite"
    with sqlite_checkpointer(str(db_file)) as saver:
        saver.put(
            {"configurable": {"thread_id": "t-1", "checkpoint_ns": ""}},
            {
                "v": 1,
                "id": "cp-1",
                "ts": "2026-09-01T00:00:00+00:00",
                "channel_values": {},
            },
            {},
            {},
        )
        saver.put_writes(
            {
                "configurable": {
                    "thread_id": "t-1",
                    "checkpoint_ns": "",
                    "checkpoint_id": "cp-1",
                }
            },
            [("c1", 10)],
            "task-1",
        )

    # Manually insert an orphan write
    conn = sqlite3.connect(db_file)
    conn.execute(
        "INSERT INTO writes (thread_id, checkpoint_ns, checkpoint_id, task_id, idx, channel, type, value) "
        "VALUES ('t-orphan', '', 'cp-orphan', 'task-x', 0, 'c1', 'null', NULL)"
    )
    conn.commit()
    conn.close()

    result = prune_sqlite_checkpoints(db_file, keep_last_n=10, clean_orphan_writes=True)
    assert result.writes_deleted == 1

    conn = sqlite3.connect(db_file)
    orphan_exists = conn.execute(
        "SELECT COUNT(*) FROM writes WHERE thread_id = 't-orphan'"
    ).fetchone()[0]
    conn.close()
    assert orphan_exists == 0


def test_prune_nonexistent_file(tmp_path: Path):
    nonexistent = tmp_path / "nonexistent.sqlite"
    result = prune_sqlite_checkpoints(nonexistent, thread_prefixes=["worker-"])
    assert result.total_checkpoints_before == 0
    assert result.checkpoints_deleted == 0


def test_cli_prune_checkpoints(sample_checkpoint_db: Path):
    from brain_research.cli.parser import build_parser

    parser = build_parser()
    args = parser.parse_args(
        [
            "prune-checkpoints",
            "--db-path",
            str(sample_checkpoint_db),
            "--worker-threads-only",
            "--dry-run",
        ]
    )
    assert args.handler(args) == 0


def test_startup_prune_trims_previous_run_threads_only(sample_checkpoint_db: Path):
    result = prune_previous_run_checkpoints(sample_checkpoint_db, keep_last_n=2)

    assert result is not None
    conn = sqlite3.connect(sample_checkpoint_db)
    counts = dict(
        conn.execute(
            "SELECT thread_id, COUNT(*) FROM checkpoints GROUP BY thread_id"
        ).fetchall()
    )
    conn.close()
    assert counts["run-old:iteration-1"] == 2
    assert counts["run-active:iteration-1"] == 2
    assert counts["worker-123:iteration-1"] == 5


def test_startup_prune_is_skipped_when_disabled_or_database_missing(
    sample_checkpoint_db: Path, tmp_path: Path
):
    assert prune_previous_run_checkpoints(sample_checkpoint_db, keep_last_n=0) is None
    assert (
        prune_previous_run_checkpoints(tmp_path / "absent.sqlite", keep_last_n=5)
        is None
    )
    conn = sqlite3.connect(sample_checkpoint_db)
    total = conn.execute("SELECT COUNT(*) FROM checkpoints").fetchone()[0]
    conn.close()
    assert total == 12
