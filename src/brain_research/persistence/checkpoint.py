"""Local SQLite checkpointer factory and retention/pruning utilities."""

from __future__ import annotations

import logging
import pickle
import sqlite3
import zlib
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
        # Every checkpoint carries the full catalog and research memory; level-1
        # deflate keeps the per-step cost low while shrinking them by an order of
        # magnitude.
        raw = pickle.dumps(obj, protocol=pickle.HIGHEST_PROTOCOL)
        return "pickle+zlib", zlib.compress(raw, 1)

    def loads_typed(self, data: tuple[str, bytes]) -> Any:
        blob_type, blob = data
        if blob_type == "pickle+zlib":
            return pickle.loads(zlib.decompress(blob))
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


class _CheckpointPrune:
    """Method-object form of `prune_sqlite_checkpoints`: locals become attributes, phases become methods."""

    def __init__(
        self,
        db_path: str | Path,
        older_than_days: float | None,
        keep_last_n: int | None,
        thread_prefixes: Sequence[str] | None,
        threads: Sequence[str] | None,
        clean_orphan_writes: bool,
        vacuum: bool,
        dry_run: bool,
        now: datetime | None,
    ) -> None:
        self.db_path = db_path
        self.older_than_days = older_than_days
        self.keep_last_n = keep_last_n
        self.thread_prefixes = thread_prefixes
        self.threads = threads
        self.clean_orphan_writes = clean_orphan_writes
        self.vacuum = vacuum
        self.dry_run = dry_run
        self.now = now

    def run(self) -> PruneResult:
        self.path = Path(self.db_path)
        if not self.path.is_file():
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
                dry_run=self.dry_run,
            )

        self.size_before = self.path.stat().st_size
        self.conn = sqlite3.connect(str(self.path))
        try:
            # Verify required tables exist
            early = self._inspect_schema()
            if early is not None:
                return early

            self._select_candidate_threads()

            self.threads_affected: list[str] = []

            early = self._report_dry_run()
            if early is not None:
                return early

            # Non-dry-run: optimize SQLite performance for bulk deletion
            self._delete_checkpoints()

            self.conn.commit()

            self._count_after_and_vacuum()

            self.conn.close()
            self.size_after = self.path.stat().st_size

            return PruneResult(
                total_checkpoints_before=self.total_cp_before,
                total_writes_before=self.total_w_before,
                total_checkpoints_after=self.total_cp_after,
                total_writes_after=self.total_w_after,
                checkpoints_deleted=self.cp_deleted,
                writes_deleted=self.w_deleted,
                threads_affected=self.threads_affected,
                size_before_bytes=self.size_before,
                size_after_bytes=self.size_after,
                vacuumed=self.vacuumed,
                dry_run=False,
            )
        except Exception:
            self.conn.close()
            raise

    def _inspect_schema(self) -> PruneResult | None:
        """Return an empty result when the checkpoint tables are absent."""
        self.table_rows = self.conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name IN ('checkpoints', 'writes')"
        ).fetchall()
        self.existing_tables = {r[0] for r in self.table_rows}
        if (
            "checkpoints" not in self.existing_tables
            or "writes" not in self.existing_tables
        ):
            self.conn.close()
            return PruneResult(
                total_checkpoints_before=0,
                total_writes_before=0,
                total_checkpoints_after=0,
                total_writes_after=0,
                checkpoints_deleted=0,
                writes_deleted=0,
                threads_affected=[],
                size_before_bytes=self.size_before,
                size_after_bytes=self.size_before,
                vacuumed=False,
                dry_run=self.dry_run,
            )
        return None

    def _select_candidate_threads(self) -> None:
        """Select the threads eligible for pruning."""
        self.total_cp_before = self.conn.execute(
            "SELECT COUNT(*) FROM checkpoints"
        ).fetchone()[0]
        self.total_w_before = self.conn.execute(
            "SELECT COUNT(*) FROM writes"
        ).fetchone()[0]

        self.saver = SqliteSaver(self.conn, serde=PickleCheckpointSerializer())
        self.all_threads = [
            r[0]
            for r in self.conn.execute(
                "SELECT DISTINCT thread_id FROM checkpoints"
            ).fetchall()
        ]

        self.cutoff = None
        if self.older_than_days is not None:
            self.reference_time = (
                self.now if self.now is not None else datetime.now(timezone.utc)
            )
            self.cutoff = self.reference_time - timedelta(days=self.older_than_days)

        # Identify candidate threads
        self.candidate_threads: list[str] = []
        for self.tid in self.all_threads:
            # 1. Explicit threads filter
            if self.threads is not None and self.tid not in self.threads:
                continue

            # 2. Thread prefix filter
            if self.thread_prefixes is not None and not any(
                self.tid.startswith(p) for p in self.thread_prefixes
            ):
                continue

            # 3. Timestamp age filter
            if self.cutoff is not None:
                self.row = self.conn.execute(
                    "SELECT type, checkpoint FROM checkpoints WHERE thread_id = ? ORDER BY checkpoint_id DESC LIMIT 1",
                    (self.tid,),
                ).fetchone()
                if self.row:
                    self.ts = _extract_checkpoint_timestamp(
                        self.saver, self.row[0], self.row[1]
                    )
                    if self.ts is not None and self.ts >= self.cutoff:
                        # Thread is newer than cutoff; skip
                        continue

            # If no filters were specified at all, only include if keep_last_n is set
            if (
                self.threads is None
                and self.thread_prefixes is None
                and self.cutoff is None
                and self.keep_last_n is None
            ):
                continue

            self.candidate_threads.append(self.tid)

    def _report_dry_run(self) -> PruneResult | None:
        """Report what would be deleted without modifying the database."""
        if self.dry_run:
            # Fast dry-run calculation without disk writes or lock contention
            self.cp_to_delete = 0
            self.w_to_delete = 0

            if self.keep_last_n is not None and self.keep_last_n > 0:
                for self.tid in self.candidate_threads:
                    self.namespaces = [
                        r[0]
                        for r in self.conn.execute(
                            "SELECT DISTINCT checkpoint_ns FROM checkpoints WHERE thread_id = ?",
                            (self.tid,),
                        ).fetchall()
                    ]
                    self.thread_modified = False
                    for self.ns in self.namespaces:
                        self.cids = [
                            r[0]
                            for r in self.conn.execute(
                                "SELECT checkpoint_id FROM checkpoints WHERE thread_id = ? AND checkpoint_ns = ? ORDER BY checkpoint_id DESC",
                                (self.tid, self.ns),
                            ).fetchall()
                        ]
                        if len(self.cids) > self.keep_last_n:
                            self.to_delete = self.cids[self.keep_last_n :]
                            self.cp_to_delete += len(self.to_delete)
                            self.placeholders = ",".join(["?"] * len(self.to_delete))
                            self.w_count = self.conn.execute(
                                f"SELECT COUNT(*) FROM writes WHERE thread_id = ? AND checkpoint_ns = ? AND checkpoint_id IN ({self.placeholders})",
                                [self.tid, self.ns, *self.to_delete],
                            ).fetchone()[0]
                            self.w_to_delete += self.w_count
                            self.thread_modified = True
                    if self.thread_modified:
                        self.threads_affected.append(self.tid)
            else:
                for self.tid in self.candidate_threads:
                    self.c_count = self.conn.execute(
                        "SELECT COUNT(*) FROM checkpoints WHERE thread_id = ?",
                        (self.tid,),
                    ).fetchone()[0]
                    self.w_count = self.conn.execute(
                        "SELECT COUNT(*) FROM writes WHERE thread_id = ?",
                        (self.tid,),
                    ).fetchone()[0]
                    self.cp_to_delete += self.c_count
                    self.w_to_delete += self.w_count
                    if self.c_count > 0 or self.w_count > 0:
                        self.threads_affected.append(self.tid)

            if self.clean_orphan_writes:
                self.orphan_w = self.conn.execute(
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
                self.w_to_delete += self.orphan_w

            self.conn.close()
            return PruneResult(
                total_checkpoints_before=self.total_cp_before,
                total_writes_before=self.total_w_before,
                total_checkpoints_after=max(
                    0, self.total_cp_before - self.cp_to_delete
                ),
                total_writes_after=max(0, self.total_w_before - self.w_to_delete),
                checkpoints_deleted=self.cp_to_delete,
                writes_deleted=self.w_to_delete,
                threads_affected=self.threads_affected,
                size_before_bytes=self.size_before,
                size_after_bytes=self.size_before,
                vacuumed=False,
                dry_run=True,
            )
        return None

    def _delete_checkpoints(self) -> None:
        """Delete old checkpoints and orphan writes."""
        self.conn.execute("PRAGMA synchronous = OFF")

        if self.keep_last_n is not None and self.keep_last_n > 0:
            for self.tid in self.candidate_threads:
                self.namespaces = [
                    r[0]
                    for r in self.conn.execute(
                        "SELECT DISTINCT checkpoint_ns FROM checkpoints WHERE thread_id = ?",
                        (self.tid,),
                    ).fetchall()
                ]
                self.thread_modified = False
                for self.ns in self.namespaces:
                    self.cids = [
                        r[0]
                        for r in self.conn.execute(
                            "SELECT checkpoint_id FROM checkpoints WHERE thread_id = ? AND checkpoint_ns = ? ORDER BY checkpoint_id DESC",
                            (self.tid, self.ns),
                        ).fetchall()
                    ]
                    if len(self.cids) > self.keep_last_n:
                        self.to_delete = self.cids[self.keep_last_n :]
                        self.delete_params = [
                            (self.tid, self.ns, cid) for cid in self.to_delete
                        ]
                        self.conn.executemany(
                            "DELETE FROM writes WHERE thread_id = ? AND checkpoint_ns = ? AND checkpoint_id = ?",
                            self.delete_params,
                        )
                        self.conn.executemany(
                            "DELETE FROM checkpoints WHERE thread_id = ? AND checkpoint_ns = ? AND checkpoint_id = ?",
                            self.delete_params,
                        )
                        self.thread_modified = True
                if self.thread_modified:
                    self.threads_affected.append(self.tid)
        else:
            # Complete deletion of candidate threads
            for self.tid in self.candidate_threads:
                self.conn.execute("DELETE FROM writes WHERE thread_id = ?", (self.tid,))
                self.conn.execute(
                    "DELETE FROM checkpoints WHERE thread_id = ?", (self.tid,)
                )
                self.threads_affected.append(self.tid)

        if self.clean_orphan_writes:
            self.conn.execute(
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

    def _count_after_and_vacuum(self) -> None:
        """Count the remaining rows and optionally vacuum."""
        self.total_cp_after = self.conn.execute(
            "SELECT COUNT(*) FROM checkpoints"
        ).fetchone()[0]
        self.total_w_after = self.conn.execute(
            "SELECT COUNT(*) FROM writes"
        ).fetchone()[0]

        self.cp_deleted = self.total_cp_before - self.total_cp_after
        self.w_deleted = self.total_w_before - self.total_w_after

        self.vacuumed = False
        if self.vacuum:
            self.conn.isolation_level = None
            self.conn.execute("VACUUM")
            self.vacuumed = True


def prune_previous_run_checkpoints(
    db_path: str | Path, *, keep_last_n: int
) -> PruneResult | None:
    """Trim earlier runs' checkpoint history at startup; ``None`` when nothing applies.

    Each graph step stores the full catalog and research memory, so history grows by
    gigabytes within hours. Worker threads are left alone; ``keep_last_n <= 0``
    disables trimming.
    """
    if keep_last_n <= 0 or not Path(db_path).exists():
        return None
    return prune_sqlite_checkpoints(
        db_path, keep_last_n=keep_last_n, thread_prefixes=("run-",)
    )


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
    return _CheckpointPrune(
        db_path=db_path,
        older_than_days=older_than_days,
        keep_last_n=keep_last_n,
        thread_prefixes=thread_prefixes,
        threads=threads,
        clean_orphan_writes=clean_orphan_writes,
        vacuum=vacuum,
        dry_run=dry_run,
        now=now,
    ).run()
