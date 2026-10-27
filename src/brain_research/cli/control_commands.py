"""CLI commands: control commands."""

from __future__ import annotations

import argparse
import json
import logging

from brain_research.application.service import AutonomousRunService
from brain_research.config import load_settings
from brain_research.persistence.runtime import (
    EmergencyStop,
    PauseControl,
    PolicyApproval,
)

logger = logging.getLogger(__name__)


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


def register(subparsers: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    """Attach this module's commands to the root parser."""
    stop = subparsers.add_parser("emergency-stop")
    stop.set_defaults(handler=_stop)
    clear = subparsers.add_parser("clear-emergency-stop")
    clear.set_defaults(handler=_clear_stop)
    pause = subparsers.add_parser("pause")
    pause.set_defaults(handler=_pause)
    resume = subparsers.add_parser("resume")
    resume.set_defaults(handler=_resume)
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
