"""Local SQLite checkpointer factory and retention/pruning utilities."""

from __future__ import annotations

import logging
import pickle
import sqlite3
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from langgraph.checkpoint.sqlite import SqliteSaver

logger = logging.getLogger(__name__)


class PickleCheckpointSerializer:
    """Use stdlib pickle for new local checkpoints.

    LangGraph's default serializer invokes the native ``ormsgpack`` extension,
    which has segfaulted on this project's CPython 3.14 runtime under the
    thread-pool checkpoint workload.  Existing msgpack rows remain readable
    through JsonPlusSerializer; all new writes avoid the native extension.
    """

    def __init__(self) -> None:
        self._legacy = JsonPlusSerializer(pickle_fallback=True)

    def dumps_typed(self, obj: Any) -> tuple[str, bytes]:
        return "pickle", pickle.dumps(obj, protocol=pickle.HIGHEST_PROTOCOL)

    def loads_typed(self, data: tuple[str, bytes]) -> Any:
        blob_type, blob = data
        if blob_type == "pickle":
            return pickle.loads(blob)
        return self._legacy.loads_typed(data)


@dataclass
class PruneResult:
    """Summary of a checkpoint pruning and vacuum operation."""

    total_checkpoints_before: int
    total_writes_before: int
    total_checkpoints_after: int
    total_writes_after: int
    checkpoints_deleted: int
    writes_deleted: int
    threads_affected: list[str]
    size_before_bytes: int
    size_after_bytes: int
    vacuumed: bool
    dry_run: bool

    @property
    def bytes_reclaimed(self) -> int:
        return max(0, self.size_before_bytes - self.size_after_bytes)

    def to_dict(self) -> dict[str, Any]:
        result = asdict(self)
        result["bytes_reclaimed"] = self.bytes_reclaimed
        return result


@contextmanager
def sqlite_checkpointer(path: str) -> Iterator[SqliteSaver]:
    """Open and initialize a durable local checkpointer."""

    with sqlite3.connect(path, check_same_thread=False) as conn:
        saver = SqliteSaver(conn, serde=PickleCheckpointSerializer())
        saver.setup()
        yield saver


def _extract_checkpoint_timestamp(
    saver: SqliteSaver,
    blob_type: str | None,
    blob: bytes | None,
) -> datetime | None:
    """Extract timestamp from serialized checkpoint blob."""
    if not blob:
        return None
    try:
        data = saver.serde.loads_typed((blob_type or "msgpack", blob))
        if isinstance(data, dict) and "ts" in data:
            ts_val = data["ts"]
            if isinstance(ts_val, str):
                dt = datetime.fromisoformat(ts_val)
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=timezone.utc)
                return dt
            if isinstance(ts_val, datetime):
                if ts_val.tzinfo is None:
                    return ts_val.replace(tzinfo=timezone.utc)
                return ts_val
    except Exception:
        logger.debug(
            "Suppressed exception in _extract_checkpoint_timestamp()", exc_info=True
        )
        pass
    return None


def prune_sqlite_checkpoints(
    db_path: str | Path = "data/checkpoints.sqlite",
    *,
    older_than_days: float | None = None,
    keep_last_n: int | None = None,
    thread_prefixes: Sequence[str] | None = None,
    threads: Sequence[str] | None = None,
    clean_orphan_writes: bool = True,
    vacuum: bool = True,
    dry_run: bool = False,
    now: datetime | None = None,
) -> PruneResult:
    """Prune old or orphan checkpoints and writes from a SQLite checkpoint database.

    Args:
        db_path: Path to the SQLite database file.
        older_than_days: If set, target threads whose latest checkpoint is older than N days.
        keep_last_n: If set and > 0, retain only the most recent N checkpoints per namespace.
                     If set to 0 or None for selected threads, removes all checkpoints for those threads.
        thread_prefixes: If set, target threads matching any of these prefixes (e.g. ('worker-',)).
        threads: If set, explicitly target these thread IDs.
        clean_orphan_writes: If True, delete writes whose checkpoint no longer exists.
        vacuum: If True and not dry_run, execute SQLite VACUUM to reclaim disk space.
        dry_run: If True, simulate the operation without committing deletions or running VACUUM.
        now: Optional current time for testing cutoff calculations.
    """
    path = Path(db_path)
    if not path.is_file():
        return PruneResult(
            total_checkpoints_before=0,
            total_writes_before=0,
            total_checkpoints_after=0,
            total_writes_after=0,
            checkpoints_deleted=0,
            writes_deleted=0,
            threads_affected=[],
            size_before_bytes=0,
            size_after_bytes=0,
            vacuumed=False,
            dry_run=dry_run,
        )

    size_before = path.stat().st_size
    conn = sqlite3.connect(str(path))
    try:
        # Verify required tables exist
        table_rows = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name IN ('checkpoints', 'writes')"
        ).fetchall()
        existing_tables = {r[0] for r in table_rows}
        if "checkpoints" not in existing_tables or "writes" not in existing_tables:
            conn.close()
            return PruneResult(
                total_checkpoints_before=0,
                total_writes_before=0,
                total_checkpoints_after=0,
                total_writes_after=0,
                checkpoints_deleted=0,
                writes_deleted=0,
                threads_affected=[],
                size_before_bytes=size_before,
                size_after_bytes=size_before,
                vacuumed=False,
                dry_run=dry_run,
            )

        total_cp_before = conn.execute("SELECT COUNT(*) FROM checkpoints").fetchone()[0]
        total_w_before = conn.execute("SELECT COUNT(*) FROM writes").fetchone()[0]

        saver = SqliteSaver(conn, serde=PickleCheckpointSerializer())
        all_threads = [
            r[0]
            for r in conn.execute(
                "SELECT DISTINCT thread_id FROM checkpoints"
            ).fetchall()
        ]

        cutoff = None
        if older_than_days is not None:
            reference_time = now if now is not None else datetime.now(timezone.utc)
            cutoff = reference_time - timedelta(days=older_than_days)

        # Identify candidate threads
        candidate_threads: list[str] = []
        for tid in all_threads:
            # 1. Explicit threads filter
            if threads is not None and tid not in threads:
                continue

            # 2. Thread prefix filter
            if thread_prefixes is not None and not any(
                tid.startswith(p) for p in thread_prefixes
            ):
                continue

            # 3. Timestamp age filter
            if cutoff is not None:
                row = conn.execute(
                    "SELECT type, checkpoint FROM checkpoints WHERE thread_id = ? ORDER BY checkpoint_id DESC LIMIT 1",
                    (tid,),
                ).fetchone()
                if row:
                    ts = _extract_checkpoint_timestamp(saver, row[0], row[1])
                    if ts is not None and ts >= cutoff:
                        # Thread is newer than cutoff; skip
                        continue

            # If no filters were specified at all, only include if keep_last_n is set
            if (
                threads is None
                and thread_prefixes is None
                and cutoff is None
                and keep_last_n is None
            ):
                continue

            candidate_threads.append(tid)

        threads_affected: list[str] = []

        if dry_run:
            # Fast dry-run calculation without disk writes or lock contention
            cp_to_delete = 0
            w_to_delete = 0

            if keep_last_n is not None and keep_last_n > 0:
                for tid in candidate_threads:
                    namespaces = [
                        r[0]
                        for r in conn.execute(
                            "SELECT DISTINCT checkpoint_ns FROM checkpoints WHERE thread_id = ?",
                            (tid,),
                        ).fetchall()
                    ]
                    thread_modified = False
                    for ns in namespaces:
                        cids = [
                            r[0]
                            for r in conn.execute(
                                "SELECT checkpoint_id FROM checkpoints WHERE thread_id = ? AND checkpoint_ns = ? ORDER BY checkpoint_id DESC",
                                (tid, ns),
                            ).fetchall()
                        ]
                        if len(cids) > keep_last_n:
                            to_delete = cids[keep_last_n:]
                            cp_to_delete += len(to_delete)
                            placeholders = ",".join(["?"] * len(to_delete))
                            w_count = conn.execute(
                                f"SELECT COUNT(*) FROM writes WHERE thread_id = ? AND checkpoint_ns = ? AND checkpoint_id IN ({placeholders})",
                                [tid, ns, *to_delete],
                            ).fetchone()[0]
                            w_to_delete += w_count
                            thread_modified = True
                    if thread_modified:
                        threads_affected.append(tid)
            else:
                for tid in candidate_threads:
                    c_count = conn.execute(
                        "SELECT COUNT(*) FROM checkpoints WHERE thread_id = ?", (tid,)
                    ).fetchone()[0]
                    w_count = conn.execute(
                        "SELECT COUNT(*) FROM writes WHERE thread_id = ?", (tid,)
                    ).fetchone()[0]
                    cp_to_delete += c_count
                    w_to_delete += w_count
                    if c_count > 0 or w_count > 0:
                        threads_affected.append(tid)

            if clean_orphan_writes:
                orphan_w = conn.execute(
                    """
                    SELECT COUNT(*) FROM writes
                    WHERE NOT EXISTS (
                        SELECT 1 FROM checkpoints c
                        WHERE c.thread_id = writes.thread_id
                          AND c.checkpoint_ns = writes.checkpoint_ns
                          AND c.checkpoint_id = writes.checkpoint_id
                    )
                    """
                ).fetchone()[0]
                w_to_delete += orphan_w

            conn.close()
            return PruneResult(
                total_checkpoints_before=total_cp_before,
                total_writes_before=total_w_before,
                total_checkpoints_after=max(0, total_cp_before - cp_to_delete),
                total_writes_after=max(0, total_w_before - w_to_delete),
                checkpoints_deleted=cp_to_delete,
                writes_deleted=w_to_delete,
                threads_affected=threads_affected,
                size_before_bytes=size_before,
                size_after_bytes=size_before,
                vacuumed=False,
                dry_run=True,
            )

        # Non-dry-run: optimize SQLite performance for bulk deletion
        conn.execute("PRAGMA synchronous = OFF")

        if keep_last_n is not None and keep_last_n > 0:
            for tid in candidate_threads:
                namespaces = [
                    r[0]
                    for r in conn.execute(
                        "SELECT DISTINCT checkpoint_ns FROM checkpoints WHERE thread_id = ?",
                        (tid,),
                    ).fetchall()
                ]
                thread_modified = False
                for ns in namespaces:
                    cids = [
                        r[0]
                        for r in conn.execute(
                            "SELECT checkpoint_id FROM checkpoints WHERE thread_id = ? AND checkpoint_ns = ? ORDER BY checkpoint_id DESC",
                            (tid, ns),
                        ).fetchall()
                    ]
                    if len(cids) > keep_last_n:
                        to_delete = cids[keep_last_n:]
                        delete_params = [(tid, ns, cid) for cid in to_delete]
                        conn.executemany(
                            "DELETE FROM writes WHERE thread_id = ? AND checkpoint_ns = ? AND checkpoint_id = ?",
                            delete_params,
                        )
                        conn.executemany(
                            "DELETE FROM checkpoints WHERE thread_id = ? AND checkpoint_ns = ? AND checkpoint_id = ?",
                            delete_params,
                        )
                        thread_modified = True
                if thread_modified:
                    threads_affected.append(tid)
        else:
            # Complete deletion of candidate threads
            for tid in candidate_threads:
                conn.execute("DELETE FROM writes WHERE thread_id = ?", (tid,))
                conn.execute("DELETE FROM checkpoints WHERE thread_id = ?", (tid,))
                threads_affected.append(tid)

        if clean_orphan_writes:
            conn.execute(
                """
                DELETE FROM writes
                WHERE NOT EXISTS (
                    SELECT 1 FROM checkpoints c
                    WHERE c.thread_id = writes.thread_id
                      AND c.checkpoint_ns = writes.checkpoint_ns
                      AND c.checkpoint_id = writes.checkpoint_id
                )
                """
            )

        conn.commit()

        total_cp_after = conn.execute("SELECT COUNT(*) FROM checkpoints").fetchone()[0]
        total_w_after = conn.execute("SELECT COUNT(*) FROM writes").fetchone()[0]

        cp_deleted = total_cp_before - total_cp_after
        w_deleted = total_w_before - total_w_after

        vacuumed = False
        if vacuum:
            conn.isolation_level = None
            conn.execute("VACUUM")
            vacuumed = True

        conn.close()
        size_after = path.stat().st_size

        return PruneResult(
            total_checkpoints_before=total_cp_before,
            total_writes_before=total_w_before,
            total_checkpoints_after=total_cp_after,
            total_writes_after=total_w_after,
            checkpoints_deleted=cp_deleted,
            writes_deleted=w_deleted,
            threads_affected=threads_affected,
            size_before_bytes=size_before,
            size_after_bytes=size_after,
            vacuumed=vacuumed,
            dry_run=False,
        )
    except Exception:
        conn.close()
        raise
