"""CLI commands: report commands."""

from __future__ import annotations

import argparse
import json
import logging
from pathlib import Path

from brain_research.application.service import AutonomousRunService
from brain_research.config import load_settings

logger = logging.getLogger(__name__)


def _report(args: argparse.Namespace) -> int:
    service = AutonomousRunService(load_settings())
    try:
        report = service.report(args.run_id)
        if report is None:
            print(json.dumps({"error": "run not found", "run_id": args.run_id}))
            return 1
        print(json.dumps(report, sort_keys=True))
    finally:
        service.close()
    return 0


def _export_report(args: argparse.Namespace) -> int:
    service = AutonomousRunService(load_settings())
    try:
        report = service.report(args.run_id)
        if report is None:
            print(json.dumps({"error": "run not found", "run_id": args.run_id}))
            return 1
        destination = Path(args.output)
        if destination.exists():
            print(
                json.dumps({"error": "output already exists", "path": str(destination)})
            )
            return 2
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(
            json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        destination.chmod(0o600)
        print(json.dumps({"output": str(destination), "run_id": args.run_id}))
    finally:
        service.close()
    return 0


def _status(args: argparse.Namespace) -> int:
    service = AutonomousRunService(load_settings())
    try:
        if args.run_id:
            report = service.report(args.run_id)
            if report is None:
                print(json.dumps({"error": "run not found", "run_id": args.run_id}))
                return 1
            print(json.dumps(report, sort_keys=True))
        else:
            print(json.dumps({"runs": service.repository.list_runs()}, sort_keys=True))
    finally:
        service.close()
    return 0


def _queue(args: argparse.Namespace) -> int:
    service = AutonomousRunService(load_settings())
    try:
        queue = service.repository.run_queue(args.run_id)
        if queue is None:
            print(json.dumps({"error": "run not found", "run_id": args.run_id}))
            return 1
        print(json.dumps({"run_id": args.run_id, "queue": queue}, sort_keys=True))
    finally:
        service.close()
    return 0


def _list_harvested(args: argparse.Namespace) -> int:
    service = AutonomousRunService(load_settings())
    try:
        from sqlalchemy import text

        with service.engine.connect() as conn:
            query = text(
                """
                SELECT DISTINCT s.candidate_id, s.metrics, s.result_json, s.observed_at,
                       e.scorecard, o.self_correlation
                FROM simulations s
                JOIN evaluations e ON s.candidate_id = e.candidate_id
                LEFT JOIN submission_operations o ON o.candidate_id = s.candidate_id
                WHERE e.passed = 1
                ORDER BY s.observed_at DESC
                """
            )
            rows = conn.execute(query).fetchall()

        items = []
        seen_alpha_ids: set[str] = set()
        for r in rows:
            metrics = json.loads(r[1]) if r[1] else {}
            res = json.loads(r[2]) if r[2] else {}
            alpha_id = res.get("alpha_id")
            # A cache-replayed simulation repeats the platform alpha; list it once (newest).
            if alpha_id:
                if alpha_id in seen_alpha_ids:
                    continue
                seen_alpha_ids.add(alpha_id)
            sh = float(metrics.get("sharpe", 0.0) or 0.0)
            if sh < args.min_sharpe:
                continue
            scorecard = json.loads(r[4]) if r[4] else {}
            self_corr = scorecard.get("self_correlation")
            if self_corr is None:
                self_corr = r[5]
            items.append(
                {
                    "alpha_id": alpha_id,
                    "candidate_id": r[0],
                    "sharpe": round(sh, 2),
                    "fitness": round(float(metrics.get("fitness", 0.0) or 0.0), 2),
                    "turnover": round(float(metrics.get("turnover", 0.0) or 0.0), 4),
                    "returns": round(float(metrics.get("returns", 0.0) or 0.0), 4),
                    "margin": round(float(metrics.get("margin", 0.0) or 0.0), 6),
                    "pnl": round(float(metrics.get("pnl", 0.0) or 0.0), 0),
                    "self_correlation": (
                        round(float(self_corr), 4) if self_corr is not None else None
                    ),
                    "self_correlation_status": (
                        "KNOWN" if self_corr is not None else "UNAVAILABLE"
                    ),
                    "observed_at": str(r[3]),
                    "approve_command": (
                        f"uv run python main.py approve-submit {alpha_id}"
                        if alpha_id
                        else None
                    ),
                }
            )
            if len(items) >= args.limit:
                break
        if getattr(args, "refresh_self_correlation", False):
            from brain_research.application.alpha_pass_report import (
                refresh_missing_self_correlation,
            )
            from brain_research.persistence.runtime import QuotaGuard

            browser = service._create_browser_adapter(QuotaGuard(service.engine))
            refresh_missing_self_correlation(browser, items)
        print(json.dumps({"harvested_alphas": items, "count": len(items)}, indent=2))
        return 0
    except Exception as exc:
        print(json.dumps({"status": "FAILED", "error": str(exc)}))
        return 1
    finally:
        service.close()


def _sync_os_pnl(args: argparse.Namespace) -> int:
    settings = load_settings()
    service = AutonomousRunService(settings)
    try:
        from brain_research.persistence.runtime import QuotaGuard

        quota = QuotaGuard(service.engine)
        browser = service._create_browser_adapter(quota)
        if hasattr(browser, "sync_os_daily_pnl"):
            count = browser.sync_os_daily_pnl(
                engine=service.engine,
                force_refresh=args.force,
                max_alphas=args.limit,
            )
            print(json.dumps({"status": "SUCCEEDED", "synced_os_alphas": count}))
            return 0
        else:
            print(
                json.dumps(
                    {
                        "status": "SKIPPED",
                        "reason": "adapter does not support sync_os_daily_pnl",
                    }
                )
            )
            return 0
    except Exception as exc:
        print(json.dumps({"status": "FAILED", "error": str(exc)}))
        return 1
    finally:
        service.close()


def register(subparsers: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    """Attach this module's commands to the root parser."""
    report = subparsers.add_parser("report")
    report.add_argument("--run-id", required=True)
    report.set_defaults(handler=_report)
    export_report = subparsers.add_parser("export-report")
    export_report.add_argument("--run-id", required=True)
    export_report.add_argument("--output", required=True)
    export_report.set_defaults(handler=_export_report)
    status = subparsers.add_parser("status")
    status.add_argument("--run-id", default=None)
    status.set_defaults(handler=_status)
    queue = subparsers.add_parser("queue")
    queue.add_argument("--run-id", required=True)
    queue.set_defaults(handler=_queue)
    harvested_cmd = subparsers.add_parser(
        "harvested",
        help="List qualified alphas harvested across research loops ready for manual submission",
    )
    harvested_cmd.add_argument(
        "--min-sharpe",
        type=float,
        default=1.25,
        help="minimum Sharpe ratio filter (default: 1.25)",
    )
    harvested_cmd.add_argument(
        "--limit",
        type=int,
        default=20,
        help="maximum number of alphas to display (default: 20)",
    )
    harvested_cmd.add_argument(
        "--refresh-self-correlation",
        action="store_true",
        help="read the platform's current self-correlation for alphas that have none stored",
    )
    harvested_cmd.set_defaults(handler=_list_harvested)
    sync_pnl = subparsers.add_parser(
        "sync-os-pnl",
        help="synchronize daily PnL series of submitted OS alphas to local database",
    )
    sync_pnl.add_argument(
        "--force",
        action="store_true",
        help="force re-download of already cached OS daily PnL series",
    )
    sync_pnl.add_argument(
        "--limit",
        type=int,
        default=100,
        help="maximum number of submitted OS alphas to sync",
    )
    sync_pnl.set_defaults(handler=_sync_os_pnl)
