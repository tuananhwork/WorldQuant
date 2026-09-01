"""Local CLI for bounded autonomous research runs and emergency controls."""

from __future__ import annotations

import argparse
import json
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
    run.set_defaults(handler=_run)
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
    approve_sub.add_argument("alpha_id_pos", nargs="?", default=None, help="Alpha ID to submit")
    approve_sub.add_argument("--alpha-id", dest="alpha_id_opt", default=None, help="Alpha ID to submit")
    approve_sub.set_defaults(handler=_approve_submit)
    probe = subparsers.add_parser("probe")
    probe.add_argument(
        "--live",
        action="store_true",
        help="execute live contract probes against external endpoints",
    )
    probe.set_defaults(handler=_probe)
    return parser


def _doctor(_: argparse.Namespace) -> int:
    settings = load_settings()
    print(json.dumps(settings.redacted(), sort_keys=True, default=str))
    return 0


def _run(args: argparse.Namespace) -> int:
    service = AutonomousRunService(load_settings())
    try:
        if args.loop:
            results = service.run_loop(
                source_uris=args.sources or None,
                run_id=args.run_id,
                max_iterations=args.max_iterations,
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
                source_uris=args.sources or None, run_id=args.run_id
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
        from brain_research.domain.models import SubmissionRequest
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


if __name__ == "__main__":
    arguments = build_parser().parse_args()
    raise SystemExit(arguments.handler(arguments))
