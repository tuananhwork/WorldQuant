"""Local CLI for bounded autonomous research runs and emergency controls."""

from __future__ import annotations

import argparse
import json
import logging
from pathlib import Path

from brain_research.adapters.live_probe import LiveContractProbe
from brain_research.application.service import AutonomousRunService
from brain_research.application.worker import AutonomousWorker
from brain_research.config import load_settings
from brain_research.persistence.runtime import (
    EmergencyStop,
    PauseControl,
    PolicyApproval,
)

logger = logging.getLogger(__name__)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="worldquant-brain")
    subparsers = parser.add_subparsers(dest="command", required=True)
    doctor = subparsers.add_parser("doctor")
    doctor.set_defaults(handler=_doctor)
    run = subparsers.add_parser("run")
    run.add_argument("--run-id", default=None)
    run.add_argument("--source", action="append", dest="sources", default=[])
    run.add_argument("--loop", action="store_true")
    run.add_argument("--max-iterations", type=int, default=None)
    run.add_argument(
        "--topic",
        dest="topic",
        default=None,
        help="optional research topic or hypothesis seed in free-form English (ADR-218)",
    )
    run.add_argument(
        "--theme",
        dest="topic",
        default=None,
        help="deprecated alias for --topic (ADR-218)",
    )
    run.set_defaults(handler=_run)
    lab = subparsers.add_parser(
        "research-lab",
        help="run opportunity-led independent research turns",
    )
    lab.add_argument("--topic", default="cross-sectional equity alpha discovery")
    lab.add_argument("--turns", type=int, default=5)
    lab.add_argument("--run-id", default=None)
    lab.add_argument("--source", action="append", dest="sources", default=[])
    lab.add_argument(
        "--start-index",
        type=int,
        default=0,
        help="rotate the first discovery lane for independent reruns",
    )
    lab.add_argument(
        "--no-expressions",
        action="store_true",
        help="stop after thesis and catalog feasibility; useful for cheap smoke tests",
    )
    lab.add_argument("--report", default=None, help="optional evidence report path")
    lab.set_defaults(handler=_research_lab)
    worker = subparsers.add_parser("worker")
    worker.add_argument("--source", action="append", dest="sources", default=[])
    worker.add_argument(
        "--max-cycles",
        type=int,
        default=None,
        help="worker cycles for pilot/smoke tests; omit for continuous mode",
    )
    worker.set_defaults(handler=_worker)
    stop = subparsers.add_parser("emergency-stop")
    stop.set_defaults(handler=_stop)
    clear = subparsers.add_parser("clear-emergency-stop")
    clear.set_defaults(handler=_clear_stop)
    pause = subparsers.add_parser("pause")
    pause.set_defaults(handler=_pause)
    resume = subparsers.add_parser("resume")
    resume.set_defaults(handler=_resume)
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
    approve = subparsers.add_parser("approve-policy")
    approve.add_argument(
        "--confirm",
        action="store_true",
        help="explicitly approve the current local policy for autonomous submit",
    )
    approve.set_defaults(handler=_approve_policy)
    approve_sub = subparsers.add_parser("approve-submit")
    approve_sub.add_argument(
        "alpha_id_pos", nargs="?", default=None, help="Alpha ID to submit"
    )
    approve_sub.add_argument(
        "--alpha-id", dest="alpha_id_opt", default=None, help="Alpha ID to submit"
    )
    approve_sub.set_defaults(handler=_approve_submit)
    check_sub = subparsers.add_parser(
        "check-submit", help="Check submission criteria via /check without submitting"
    )
    check_sub.add_argument(
        "alpha_id_pos", nargs="?", default=None, help="Alpha ID to check"
    )
    check_sub.add_argument(
        "--alpha-id", dest="alpha_id_opt", default=None, help="Alpha ID to check"
    )
    check_sub.set_defaults(handler=_check_submit)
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
    harvested_cmd.set_defaults(handler=_list_harvested)
    probe = subparsers.add_parser("probe")
    probe.add_argument(
        "--live",
        action="store_true",
        help="execute live contract probes against external endpoints",
    )
    probe.set_defaults(handler=_probe)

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

    catalog_cmd = subparsers.add_parser(
        "catalog", help="manage local rich data catalog snapshot"
    )
    catalog_sub = catalog_cmd.add_subparsers(dest="catalog_action", required=True)

    catalog_check = catalog_sub.add_parser(
        "check", help="check if WorldQuant platform has new data fields or operators"
    )
    catalog_check.add_argument(
        "--check-operators",
        action="store_true",
        default=False,
        help="also query /operators to inspect operator delta",
    )
    catalog_check.set_defaults(handler=_catalog_check)

    catalog_sync_parser = catalog_sub.add_parser(
        "sync", help="manually sync rich metadata for all data fields and operators"
    )
    catalog_sync_parser.add_argument(
        "--delay",
        type=float,
        default=2.1,
        help="seconds to pause between pagination requests (default: 2.1)",
    )
    catalog_sync_parser.add_argument(
        "--force-operators",
        action="store_true",
        default=False,
        help="force refresh operators from /operators even if local snapshot is valid",
    )
    catalog_sync_parser.add_argument(
        "--operators-only",
        action="store_true",
        default=False,
        help="only sync operators snapshot without paging data fields",
    )
    catalog_sync_parser.add_argument(
        "--vector-only",
        action="store_true",
        default=False,
        help="index local catalog snapshot into vector store without network fetch",
    )
    catalog_sync_parser.set_defaults(handler=_catalog_sync)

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

    return parser


def _doctor(_: argparse.Namespace) -> int:
    settings = load_settings()
    info = settings.redacted()
    cat_path = settings.artifact_root / "catalog_snapshot.json"
    if not cat_path.is_file():
        alt_cat = settings.artifact_root / "fields" / "catalog_snapshot.json"
        if alt_cat.is_file():
            cat_path = alt_cat
    if cat_path.is_file():
        try:
            from brain_research.adapters.direct_api import (
                _is_rich_catalog,
                _normalize_catalog_snapshot_payload,
            )
            from brain_research.domain.alpha_default_catalog import BrainCatalog

            raw_catalog = json.loads(cat_path.read_text(encoding="utf-8"))
            cat = BrainCatalog.model_validate(
                _normalize_catalog_snapshot_payload(raw_catalog)
            )
            rich_count = sum(
                1
                for f in cat.fields
                if f.category not in {"unknown", "account", ""}
                and bool(f.description.strip())
            )
            info["catalog_status"] = {
                "snapshot_exists": True,
                "version": cat.catalog_version,
                "total_fields": len(cat.fields),
                "rich_metadata_fields": rich_count,
                "operators_count": len(cat.operators),
                "runtime_usable": _is_rich_catalog(cat),
            }
        except Exception as exc:
            info["catalog_status"] = {"snapshot_exists": True, "error": str(exc)}
    else:
        info["catalog_status"] = {"snapshot_exists": False}

    op_path = settings.artifact_root / "operators_snapshot.json"
    if not op_path.is_file():
        alt_op = settings.artifact_root / "operators" / "operators_snapshot.json"
        if alt_op.is_file():
            op_path = alt_op
    if op_path.is_file():
        try:
            op_data = json.loads(op_path.read_text(encoding="utf-8"))
            info["operators_snapshot_status"] = {
                "snapshot_exists": True,
                "fetched_at": op_data.get("fetched_at"),
                "record_count": op_data.get("record_count"),
                "sha256": op_data.get("sha256"),
            }
        except Exception as exc:
            info["operators_snapshot_status"] = {
                "snapshot_exists": True,
                "error": str(exc),
            }
    else:
        info["operators_snapshot_status"] = {"snapshot_exists": False}

    try:
        from brain_research.adapters.vector_store import get_vector_store_client

        v_client = get_vector_store_client()
        if v_client.collection_exists("wq_datafields"):
            c_info = v_client.get_collection("wq_datafields")
            p_cnt = (
                getattr(c_info, "points_count", None)
                or getattr(c_info, "vectors_count", 0)
                or 0
            )
            info["vector_catalog_status"] = {
                "collection_exists": True,
                "points_count": p_cnt,
            }
        else:
            info["vector_catalog_status"] = {
                "collection_exists": False,
                "points_count": 0,
            }
    except Exception as exc:
        info["vector_catalog_status"] = {"error": str(exc)}

    print(json.dumps(info, sort_keys=True, default=str))
    return 0


def _catalog_check(args: argparse.Namespace) -> int:
    from brain_research.adapters.catalog_sync import (
        check_catalog_delta,
        load_operators_snapshot,
    )

    settings = load_settings()
    try:
        check_ops = getattr(args, "check_operators", False)
        delta = check_catalog_delta(settings, check_operators=check_ops)
        output = delta.to_dict()
        cached_ops = load_operators_snapshot(settings, ttl_seconds=None)
        if cached_ops is not None:
            _, op_meta = cached_ops
            output["operators_snapshot"] = {
                "exists": True,
                "fetched_at": op_meta.get("fetched_at"),
                "record_count": op_meta.get("record_count"),
                "sha256": op_meta.get("sha256"),
            }
        print(json.dumps(output, indent=2, sort_keys=True))
        if delta.status == "NEW_FIELDS_AVAILABLE":
            print(
                f"\n[NOTICE] {len(delta.new_fields)} new field(s) available on WorldQuant BRAIN platform. "
                "Run 'python main.py catalog sync' to download rich metadata.",
                flush=True,
            )
        elif delta.status == "NEW_OPERATORS_AVAILABLE":
            print(
                f"\n[NOTICE] {len(delta.new_operators)} new operator(s) available on WorldQuant BRAIN platform. "
                "Run 'python main.py catalog sync --operators-only' to update operators.",
                flush=True,
            )
        return 0
    except Exception as exc:
        print(json.dumps({"error": str(exc), "status": "FAILED"}, indent=2))
        return 1


def _catalog_sync(args: argparse.Namespace) -> int:
    from brain_research.adapters.catalog_sync import sync_operators, sync_rich_catalog

    settings = load_settings()
    if getattr(args, "vector_only", False):
        print(
            "Starting vector embedding indexing for local catalog snapshot...",
            flush=True,
        )
        try:
            from brain_research.adapters.vector_store import index_catalog_datafields
            from brain_research.domain.alpha import resolve_active_catalog

            cat = resolve_active_catalog()
            count = index_catalog_datafields(cat)
            print(
                json.dumps(
                    {
                        "status": "SUCCESS",
                        "indexed_fields_count": count,
                        "collection": "wq_datafields",
                    },
                    indent=2,
                ),
                flush=True,
            )
            return 0
        except Exception as exc:
            print(json.dumps({"error": str(exc), "status": "FAILED"}, indent=2))
            return 1

    if getattr(args, "operators_only", False):
        print(
            f"Starting operators catalog sync from {settings.wqb_api_base_url}...",
            flush=True,
        )
        try:
            ops = sync_operators(settings, force_refresh=True)
            print(
                json.dumps(
                    {
                        "status": "SUCCESS",
                        "operators_count": len(ops),
                        "endpoint": "/operators",
                    },
                    indent=2,
                ),
                flush=True,
            )
            return 0
        except Exception as exc:
            print(json.dumps({"error": str(exc), "status": "FAILED"}, indent=2))
            return 1

    print(
        f"Starting rich catalog sync from {settings.wqb_api_base_url} (delay={args.delay}s)...",
        flush=True,
    )

    def on_progress(loaded: int, total: int, page: int) -> None:
        pct = (loaded / total * 100) if total else 0
        print(
            f"  [Page {page:02d}] Synced {loaded}/{total} fields ({pct:.1f}%)...",
            flush=True,
        )

    try:
        force_ops = getattr(args, "force_operators", False)
        catalog = sync_rich_catalog(
            settings,
            delay_seconds=args.delay,
            force_refresh_operators=force_ops,
            progress_callback=on_progress,
        )
        # Automatically index into local Qdrant vector store
        indexed_vec_count = 0
        try:
            from brain_research.adapters.vector_store import index_catalog_datafields

            indexed_vec_count = index_catalog_datafields(catalog)
        except Exception as vec_exc:
            logger.debug(
                "Automatic vector indexing on catalog sync skipped: %s", vec_exc
            )

        print(
            json.dumps(
                {
                    "status": "SUCCESS",
                    "catalog_version": catalog.catalog_version,
                    "fields_count": len(catalog.fields),
                    "operators_count": len(catalog.operators),
                    "vector_indexed_count": indexed_vec_count,
                },
                indent=2,
            ),
            flush=True,
        )
        return 0
    except Exception as exc:
        print(json.dumps({"error": str(exc), "status": "FAILED"}, indent=2))
        return 1


def _run(args: argparse.Namespace) -> int:
    service = AutonomousRunService(load_settings())
    try:
        if args.loop:
            results = service.run_loop(
                source_uris=args.sources or None,
                run_id=args.run_id,
                max_iterations=args.max_iterations,
                topic=getattr(args, "topic", None),
            )
            print(
                json.dumps(
                    {
                        "run_id": results[-1].run_id if results else args.run_id,
                        "iterations": [
                            {
                                "iteration_id": result.iteration_id,
                                "status": result.status.value,
                                "current_node": result.current_node,
                            }
                            for result in results
                        ],
                    },
                    sort_keys=True,
                ),
                flush=True,
            )
        else:
            result = service.run_once(
                source_uris=args.sources or None,
                run_id=args.run_id,
                topic=getattr(args, "topic", None),
            )
            print(
                json.dumps(
                    {
                        "run_id": result.run_id,
                        "status": result.status.value,
                        "current_node": result.current_node,
                    },
                    sort_keys=True,
                ),
                flush=True,
            )
    finally:
        service.close()
    return 0


def _research_lab(args: argparse.Namespace) -> int:
    from brain_research.application.research_lab import ResearchLab

    settings = load_settings()
    lab = ResearchLab(
        settings,
        generate_expressions=not args.no_expressions,
    )
    try:
        report = lab.run(
            topic=args.topic,
            turns=args.turns,
            run_id=args.run_id,
            source_uris=args.sources or None,
            start_index=args.start_index,
            report_path=args.report,
        )
        print(json.dumps(report.model_dump(mode="json"), indent=2, sort_keys=True))
        return (
            0
            if report.independent and len(report.turns) == report.requested_turns
            else 2
        )
    except Exception as exc:
        print(json.dumps({"error": str(exc), "status": "FAILED"}, indent=2))
        return 1
    finally:
        lab.close()


def _worker(args: argparse.Namespace) -> int:
    service = AutonomousRunService(load_settings())
    try:
        results = AutonomousWorker(service).run_forever(
            source_uris=args.sources or None,
            max_cycles=args.max_cycles,
        )
        print(
            json.dumps(
                {
                    "iterations": [
                        {
                            "run_id": result.run_id,
                            "iteration_id": result.iteration_id,
                            "status": result.status.value,
                            "current_node": result.current_node,
                        }
                        for result in results
                    ]
                },
                sort_keys=True,
            )
        )
    finally:
        service.close()
    return 0


def _stop(_: argparse.Namespace) -> int:
    stop = EmergencyStop(load_settings().emergency_stop_path)
    stop.set()
    print("emergency stop active")
    return 0


def _clear_stop(_: argparse.Namespace) -> int:
    stop = EmergencyStop(load_settings().emergency_stop_path)
    stop.clear()
    print("emergency stop cleared")
    return 0


def _pause(_: argparse.Namespace) -> int:
    pause = PauseControl(load_settings().pause_path)
    pause.set()
    print("research paused")
    return 0


def _resume(_: argparse.Namespace) -> int:
    pause = PauseControl(load_settings().pause_path)
    pause.clear()
    print("research resumed")
    return 0


def _approve_policy(args: argparse.Namespace) -> int:
    if not args.confirm:
        print("refusing policy approval without --confirm")
        return 2
    settings = load_settings()
    PolicyApproval(settings.policy_approval_path).approve()
    print("autonomous submit policy approved locally")
    return 0


def _approve_submit(args: argparse.Namespace) -> int:
    alpha_id = args.alpha_id_opt or args.alpha_id_pos
    if not alpha_id:
        print(json.dumps({"error": "alpha_id is required", "status": "FAILED"}))
        return 1

    settings = load_settings()
    service = AutonomousRunService(settings)
    try:
        from brain_research.application.submission import SubmissionService
        from brain_research.domain.models_execution import SubmissionRequest
        from brain_research.persistence.runtime import QuotaGuard
        from brain_research.persistence.submissions import SqlAlchemySubmissionStore

        store = SqlAlchemySubmissionStore(service.engine)
        quota = QuotaGuard(service.engine)
        browser = service._create_browser_adapter(quota)
        sub_service = SubmissionService(store, browser)

        request = SubmissionRequest(
            operation_key=f"manual-approve-{alpha_id}",
            candidate_id=alpha_id,
            candidate_fingerprint=f"fp-{alpha_id}",
            policy_version="manual-approval",
            evidence_refs=[alpha_id],
            autonomous_submit_enabled=True,
            alpha_id=alpha_id,
        )
        record = sub_service.submit(request)
        print(
            json.dumps(
                {
                    "alpha_id": alpha_id,
                    "status": record.status.value,
                    "operation_key": record.operation_key,
                },
                sort_keys=True,
            )
        )
        return 0
    except Exception as exc:
        print(json.dumps({"error": str(exc), "alpha_id": alpha_id, "status": "FAILED"}))
        return 1
    finally:
        service.close()


def _check_submit(args: argparse.Namespace) -> int:
    alpha_id = args.alpha_id_opt or args.alpha_id_pos
    if not alpha_id:
        print(json.dumps({"error": "alpha_id is required", "status": "FAILED"}))
        return 1

    settings = load_settings()
    service = AutonomousRunService(settings)
    try:
        from brain_research.persistence.runtime import QuotaGuard

        quota = QuotaGuard(service.engine)
        browser = service._create_browser_adapter(quota)
        data = browser.check_submission(alpha_id, poll_pending=True)
        print(json.dumps(data, indent=2))
        return 0
    except Exception as exc:
        print(json.dumps({"error": str(exc), "alpha_id": alpha_id, "status": "FAILED"}))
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


def _list_harvested(args: argparse.Namespace) -> int:
    service = AutonomousRunService(load_settings())
    try:
        from sqlalchemy import text

        with service.engine.connect() as conn:
            query = text(
                """
                SELECT DISTINCT s.candidate_id, s.metrics, s.result_json, s.observed_at
                FROM simulations s
                JOIN evaluations e ON s.candidate_id = e.candidate_id
                WHERE e.passed = 1
                ORDER BY s.observed_at DESC
                """
            )
            rows = conn.execute(query).fetchall()

        items = []
        for r in rows:
            metrics = json.loads(r[1]) if r[1] else {}
            res = json.loads(r[2]) if r[2] else {}
            alpha_id = res.get("alpha_id")
            sh = float(metrics.get("sharpe", 0.0) or 0.0)
            if sh < args.min_sharpe:
                continue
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
        print(json.dumps({"harvested_alphas": items, "count": len(items)}, indent=2))
        return 0
    except Exception as exc:
        print(json.dumps({"status": "FAILED", "error": str(exc)}))
        return 1
    finally:
        service.close()


def _probe(args: argparse.Namespace) -> int:
    settings = load_settings()
    probe = LiveContractProbe(settings)
    summary = probe.run_all_probes(live=args.live)
    print(json.dumps(summary.model_dump(mode="json"), indent=2, sort_keys=True))
    return 0 if summary.overall_status == "PASS" else 1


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


if __name__ == "__main__":
    arguments = build_parser().parse_args()
    raise SystemExit(arguments.handler(arguments))
