"""CLI commands: maintenance commands."""

from __future__ import annotations

import argparse
import json
import logging
from pathlib import Path

from brain_research.application.service import AutonomousRunService
from brain_research.config import load_settings

logger = logging.getLogger(__name__)


def _prune_checkpoints(args: argparse.Namespace) -> int:
    from brain_research.persistence.checkpoint import prune_sqlite_checkpoints

    prefixes = list(args.thread_prefixes)
    if args.worker_threads_only and "worker-" not in prefixes:
        prefixes.append("worker-")

    threads = args.threads if args.threads else None
    thread_prefixes = prefixes if prefixes else None

    if (
        threads is None
        and thread_prefixes is None
        and args.older_than_days is None
        and args.keep_last_n is None
    ):
        print(
            json.dumps(
                {
                    "error": (
                        "Must specify at least one prune filter: "
                        "--worker-threads-only, --older-than-days, --keep-last-n, --thread, or --thread-prefix"
                    ),
                    "status": "FAILED",
                }
            )
        )
        return 1

    db_path = Path(args.db_path)
    if not db_path.exists():
        print(
            json.dumps(
                {
                    "error": f"database file does not exist: {db_path}",
                    "status": "FAILED",
                }
            )
        )
        return 1

    try:
        result = prune_sqlite_checkpoints(
            db_path=db_path,
            older_than_days=args.older_than_days,
            keep_last_n=args.keep_last_n,
            thread_prefixes=thread_prefixes,
            threads=threads,
            clean_orphan_writes=True,
            vacuum=not args.no_vacuum,
            dry_run=args.dry_run,
        )
        print(json.dumps(result.to_dict(), indent=2, sort_keys=True))
        return 0
    except Exception as exc:
        print(json.dumps({"error": str(exc), "status": "FAILED"}))
        return 1


def _prune_orphaned_experiments(args: argparse.Namespace) -> int:
    settings = load_settings()
    service = AutonomousRunService(settings)
    try:
        if not args.confirm:
            count = service.repository.count_orphaned_experiments()
            print(json.dumps({"dry_run": True, "orphaned_experiments": count}))
            return 0
        purged = service.repository.purge_orphaned_experiments()
        print(json.dumps({"purged_experiments": purged}))
        return 0
    except Exception as exc:
        print(json.dumps({"error": str(exc), "status": "FAILED"}))
        return 1
    finally:
        service.close()


def register(subparsers: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    """Attach this module's commands to the root parser."""
    prune_cp = subparsers.add_parser(
        "prune-checkpoints",
        help="prune old or worker checkpoints from sqlite and vacuum disk space",
    )
    prune_cp.add_argument(
        "--db-path",
        default="data/checkpoints.sqlite",
        help="path to checkpoints.sqlite (default: data/checkpoints.sqlite)",
    )
    prune_cp.add_argument(
        "--older-than-days",
        type=float,
        default=None,
        help="prune threads whose latest checkpoint is older than N days",
    )
    prune_cp.add_argument(
        "--keep-last-n",
        type=int,
        default=None,
        help="keep only N most recent checkpoints per namespace for targeted threads",
    )
    prune_cp.add_argument(
        "--worker-threads-only",
        action="store_true",
        help="target threads starting with 'worker-'",
    )
    prune_cp.add_argument(
        "--thread",
        action="append",
        dest="threads",
        default=[],
        help="specific thread_id to prune (can specify multiple)",
    )
    prune_cp.add_argument(
        "--thread-prefix",
        action="append",
        dest="thread_prefixes",
        default=[],
        help="thread prefix to prune (can specify multiple)",
    )
    prune_cp.add_argument(
        "--no-vacuum",
        action="store_true",
        help="skip VACUUM step after deletion",
    )
    prune_cp.add_argument(
        "--dry-run",
        action="store_true",
        help="report what would be pruned without deleting or vacuuming",
    )
    prune_cp.set_defaults(handler=_prune_checkpoints)
    prune_orphaned = subparsers.add_parser(
        "prune-orphaned-experiments",
        help="purge orphaned experiment records from database",
    )
    prune_orphaned.add_argument(
        "--confirm",
        action="store_true",
        default=False,
        help="execute deletion of orphaned experiment records (default: False, dry-run only)",
    )
    prune_orphaned.add_argument(
        "--dry-run",
        action="store_true",
        default=False,
        help="explicit dry-run flag (default behavior without --confirm)",
    )
    prune_orphaned.set_defaults(handler=_prune_orphaned_experiments)
