#!/usr/bin/env python3
"""Purge test artifacts and test runs from local SQLite database and checkpoints."""

from __future__ import annotations

import argparse
import sqlite3
import sys
from pathlib import Path


def get_file_size_str(path: Path) -> str:
    if not path.exists():
        return "0 B"
    size = path.stat().st_size
    for unit in ["B", "KB", "MB", "GB"]:
        if size < 1024:
            return f"{size:.2f} {unit}"
        size /= 1024
    return f"{size:.2f} TB"


def purge_test_data(
    db_path: Path,
    checkpoint_path: Path,
    confirm: bool = False,
) -> int:
    if not db_path.exists() and not checkpoint_path.exists():
        print(f"Neither {db_path} nor {checkpoint_path} exists.")
        return 0

    print("=" * 60)
    print("WORLDQUANT BRAIN RESEARCH - TEST DATA PURGE & ISOLATION")
    print("=" * 60)
    print(f"Mode: {'CONFIRMED (DESTRUCTIVE)' if confirm else 'DRY-RUN (NO CHANGES)'}")
    print(f"Main DB:       {db_path} ({get_file_size_str(db_path)})")
    print(f"Checkpoint DB: {checkpoint_path} ({get_file_size_str(checkpoint_path)})")
    print("-" * 60)

    # 1. Inspect Main Database
    if db_path.exists():
        conn = sqlite3.connect(str(db_path))
        cur = conn.cursor()

        # Find test runs
        cur.execute("SELECT run_id FROM runs WHERE run_id LIKE 'test%'")
        test_run_ids = {r[0] for r in cur.fetchall()}
        print(f"Identified {len(test_run_ids)} test runs: {sorted(test_run_ids)}")

        # Find test candidates
        placeholders = ",".join("?" for _ in test_run_ids) if test_run_ids else "''"
        params = list(test_run_ids)

        cur.execute(f"SELECT candidate_id FROM candidates WHERE run_id IN ({placeholders})", params)
        test_cand_ids = {r[0] for r in cur.fetchall()}
        print(f"Identified {len(test_cand_ids)} test candidates.")

        cand_placeholders = ",".join("?" for _ in test_cand_ids) if test_cand_ids else "''"
        cand_params = list(test_cand_ids)

        tables_to_purge = [
            ("audit_events", f"run_id IN ({placeholders})", params),
            ("simulations", f"candidate_id IN ({cand_placeholders})", cand_params),
            ("evaluations", f"candidate_id IN ({cand_placeholders})", cand_params),
            ("submission_operations", f"candidate_id IN ({cand_placeholders})", cand_params),
            ("experiments", f"run_id IN ({placeholders})", params),
            ("candidates", f"run_id IN ({placeholders})", params),
            ("research_findings", f"run_id IN ({placeholders})", params),
            ("research_hypotheses", f"run_id IN ({placeholders})", params),
            ("research_packets", f"run_id IN ({placeholders})", params),
            ("research_memory_snapshots", f"run_id IN ({placeholders})", params),
            ("experiment_ledger", f"run_id IN ({placeholders})", params),
            ("iterations", f"run_id IN ({placeholders})", params),
            ("run_leases", f"run_id IN ({placeholders})", params),
            ("runs", f"run_id IN ({placeholders})", params),
        ]

        print("\nPurge plan for main database:")
        for table, condition, p in tables_to_purge:
            try:
                cnt = cur.execute(f"SELECT COUNT(*) FROM {table} WHERE {condition}", p).fetchone()[0]
                print(f"  - {table:<26}: {cnt} rows to delete")
            except sqlite3.OperationalError:
                pass

        if confirm and test_run_ids:
            cur.execute("PRAGMA foreign_keys=OFF")
            for table, condition, p in tables_to_purge:
                try:
                    cur.execute(f"DELETE FROM {table} WHERE {condition}", p)
                except sqlite3.OperationalError as e:
                    print(f"  Warning deleting from {table}: {e}")
            conn.commit()
            print("\nExecuting VACUUM on main database...")
            cur.execute("VACUUM")
            conn.close()
            print(f"Main DB new size: {get_file_size_str(db_path)}")
        else:
            conn.close()

    # 2. Inspect Checkpoints Database
    if checkpoint_path.exists():
        conn = sqlite3.connect(str(checkpoint_path))
        cur = conn.cursor()

        # Find test threads
        cur.execute("SELECT DISTINCT thread_id FROM checkpoints")
        all_threads = [r[0] for r in cur.fetchall()]
        test_threads = [
            t for t in all_threads
            if t.startswith("test")
            or "test" in t.lower()
            or t.startswith("stream-test")
        ]
        print(f"\nIdentified {len(test_threads)} test threads in checkpoints: {test_threads}")

        t_placeholders = ",".join("?" for _ in test_threads) if test_threads else "''"
        t_params = list(test_threads)

        cp_cnt = cur.execute(
            f"SELECT COUNT(*) FROM checkpoints WHERE thread_id IN ({t_placeholders})", t_params
        ).fetchone()[0]
        wr_cnt = cur.execute(
            f"SELECT COUNT(*) FROM writes WHERE thread_id IN ({t_placeholders})", t_params
        ).fetchone()[0]

        print(f"Checkpoints to delete: {cp_cnt}")
        print(f"Writes to delete:      {wr_cnt}")

        if confirm and test_threads:
            cur.execute(f"DELETE FROM checkpoints WHERE thread_id IN ({t_placeholders})", t_params)
            cur.execute(f"DELETE FROM writes WHERE thread_id IN ({t_placeholders})", t_params)
            conn.commit()
            print("\nExecuting VACUUM on checkpoint database...")
            cur.execute("VACUUM")
            conn.close()
            print(f"Checkpoint DB new size: {get_file_size_str(checkpoint_path)}")
        else:
            conn.close()

    print("-" * 60)
    if not confirm:
        print("Dry run complete. To execute changes, run:")
        print("  uv run python scripts/purge_test_data.py --confirm")
    else:
        print("Purge and vacuum completed successfully.")
    print("=" * 60)
    return 0


def main() -> None:
    parser = argparse.ArgumentParser(description="Purge test data from local databases.")
    parser.add_argument(
        "--db-path",
        type=Path,
        default=Path(".local/brain-research.db"),
        help="Path to main SQLite database",
    )
    parser.add_argument(
        "--checkpoint-path",
        type=Path,
        default=Path(".local/checkpoints.sqlite"),
        help="Path to checkpoints SQLite database",
    )
    parser.add_argument(
        "--confirm",
        action="store_true",
        default=False,
        help="Actually delete data and vacuum databases",
    )
    args = parser.parse_args()
    sys.exit(purge_test_data(args.db_path, args.checkpoint_path, confirm=args.confirm))


if __name__ == "__main__":
    main()
