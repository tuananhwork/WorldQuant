#!/usr/bin/env python3
"""CLI script to prune old/worker checkpoints from checkpoints.sqlite and vacuum."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

# Ensure src is on Python path
repo_root = Path(__file__).resolve().parent.parent
if str(repo_root / "src") not in sys.path:
    sys.path.insert(0, str(repo_root / "src"))

from brain_research.persistence.checkpoint import prune_sqlite_checkpoints  # noqa: E402


def format_bytes(num_bytes: int) -> str:
    """Format byte count as human-readable string."""
    for unit in ["B", "KB", "MB", "GB", "TB"]:
        if abs(num_bytes) < 1024.0:
            return f"{num_bytes:3.1f} {unit}"
        num_bytes /= 1024.0
    return f"{num_bytes:.1f} PB"


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Prune old or worker checkpoints from checkpoints.sqlite and VACUUM disk space."
    )
    parser.add_argument(
        "--db-path",
        default=".local/checkpoints.sqlite",
        help="Path to checkpoints.sqlite (default: .local/checkpoints.sqlite)",
    )
    parser.add_argument(
        "--older-than-days",
        type=float,
        default=None,
        help="Prune threads whose latest checkpoint is older than N days",
    )
    parser.add_argument(
        "--keep-last-n",
        type=int,
        default=None,
        help="Keep only N most recent checkpoints per namespace for targeted threads",
    )
    parser.add_argument(
        "--worker-threads-only",
        action="store_true",
        help="Target threads starting with 'worker-' (e.g. stopped/orphaned workers)",
    )
    parser.add_argument(
        "--thread",
        action="append",
        dest="threads",
        default=[],
        help="Specific thread_id to prune (can specify multiple)",
    )
    parser.add_argument(
        "--thread-prefix",
        action="append",
        dest="thread_prefixes",
        default=[],
        help="Thread prefix to prune (can specify multiple)",
    )
    parser.add_argument(
        "--no-vacuum",
        action="store_true",
        help="Skip VACUUM step after deletion",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Report what would be pruned without deleting or vacuuming",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Output result in JSON format",
    )

    args = parser.parse_args()

    prefixes = list(args.thread_prefixes)
    if args.worker_threads_only and "worker-" not in prefixes:
        prefixes.append("worker-")

    threads = args.threads if args.threads else None
    thread_prefixes = prefixes if prefixes else None

    # Safety check: if no selection criteria and no keep_last_n provided
    if (
        threads is None
        and thread_prefixes is None
        and args.older_than_days is None
        and args.keep_last_n is None
    ):
        print(
            "Error: Must specify at least one prune filter: "
            "--worker-threads-only, --older-than-days, --keep-last-n, --thread, or --thread-prefix.",
            file=sys.stderr,
        )
        return 1

    db_file = Path(args.db_path)
    if not db_file.exists():
        print(f"Error: Database file does not exist: {db_file}", file=sys.stderr)
        return 1

    result = prune_sqlite_checkpoints(
        db_path=db_file,
        older_than_days=args.older_than_days,
        keep_last_n=args.keep_last_n,
        thread_prefixes=thread_prefixes,
        threads=threads,
        clean_orphan_writes=True,
        vacuum=not args.no_vacuum,
        dry_run=args.dry_run,
    )

    if args.json:
        print(json.dumps(result.to_dict(), indent=2))
        return 0

    mode_str = "[DRY RUN] " if result.dry_run else ""
    print(f"{mode_str}Pruning summary for {db_file}:")
    print(f"  Affected threads:     {len(result.threads_affected)}")
    for tid in result.threads_affected[:10]:
        print(f"    - {tid}")
    if len(result.threads_affected) > 10:
        print(f"    ... and {len(result.threads_affected) - 10} more")
    print(f"  Checkpoints:          {result.total_checkpoints_before} -> {result.total_checkpoints_after} (deleted {result.checkpoints_deleted})")
    print(f"  Writes:               {result.total_writes_before} -> {result.total_writes_after} (deleted {result.writes_deleted})")
    print(f"  File size:            {format_bytes(result.size_before_bytes)} -> {format_bytes(result.size_after_bytes)}")
    if not result.dry_run:
        print(f"  Space reclaimed:      {format_bytes(result.bytes_reclaimed)}")
        print(f"  Vacuumed:             {result.vacuumed}")

    return 0


if __name__ == "__main__":
    sys.exit(main())
