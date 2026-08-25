"""Local CLI for bounded autonomous research runs and emergency controls."""

from __future__ import annotations

import argparse
import json

from brain_research.application.service import AutonomousRunService
from brain_research.config import load_settings
from brain_research.persistence.runtime import EmergencyStop


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="worldquant-brain")
    subparsers = parser.add_subparsers(dest="command", required=True)
    doctor = subparsers.add_parser("doctor")
    doctor.set_defaults(handler=_doctor)
    run = subparsers.add_parser("run")
    run.add_argument("--run-id", default=None)
    run.add_argument("--source", action="append", dest="sources", default=[])
    run.set_defaults(handler=_run)
    stop = subparsers.add_parser("emergency-stop")
    stop.set_defaults(handler=_stop)
    clear = subparsers.add_parser("clear-emergency-stop")
    clear.set_defaults(handler=_clear_stop)
    return parser


def _doctor(_: argparse.Namespace) -> int:
    settings = load_settings()
    print(json.dumps(settings.redacted(), sort_keys=True, default=str))
    return 0


def _run(args: argparse.Namespace) -> int:
    service = AutonomousRunService(load_settings())
    try:
        result = service.run_once(source_uris=args.sources or None, run_id=args.run_id)
        print(
            json.dumps(
                {
                    "run_id": result.run_id,
                    "status": result.status.value,
                    "current_node": result.current_node,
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


if __name__ == "__main__":
    arguments = build_parser().parse_args()
    raise SystemExit(arguments.handler(arguments))
