"""Secret-free local notifications and webhook delivery for operator-visible terminal states."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx

from brain_research.application.submission import PreflightResult


class LocalNotificationSink:
    """Append compact JSONL notifications without persisting sensitive state."""

    def __init__(self, path: Path) -> None:
        self.path = path

    def emit(
        self,
        *,
        run_id: str,
        status: str,
        event_type: str,
        candidate_id: str | None = None,
        **kwargs: Any,
    ) -> None:
        payload: dict[str, Any] = {
            "created_at": datetime.now(timezone.utc).isoformat(),
            "run_id": run_id,
            "status": status,
            "event_type": event_type,
            "candidate_id": candidate_id,
        }
        if kwargs:
            payload["extra"] = str(kwargs)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(payload, sort_keys=True) + "\n")


class NotificationManager:
    """Manages notifications and webhooks for alpha preflight approval and submit events."""

    def __init__(
        self,
        webhook_url: str | None = None,
        sink: LocalNotificationSink | None = None,
    ) -> None:
        self.webhook_url = webhook_url
        self.sink = sink

    def send_webhook(self, payload: dict[str, Any], url: str | None = None) -> bool:
        """Post notification JSON payload to webhook URL safely."""
        target_url = url or self.webhook_url
        if not target_url:
            return False
        try:
            with httpx.Client(timeout=5.0) as client:
                resp = client.post(target_url, json=payload)
                return resp.is_success
        except Exception:
            return False

    def notify_preflight_passed(
        self,
        *,
        run_id: str,
        alpha_id: str,
        expression: str | None = None,
        sharpe: float | None = None,
        pnl: float | None = None,
        returns: float | None = None,
        turnover: float | None = None,
        fitness: float | None = None,
        autonomous_submit_enabled: bool = False,
        preflight_result: PreflightResult | dict[str, Any] | None = None,
        metrics: dict[str, float] | None = None,
    ) -> dict[str, Any]:
        """Send notification when an alpha passes preflight.

        If autonomous_submit_enabled=True: notifies automatic submission success.
        If autonomous_submit_enabled=False: notifies 'Alpha Ready for Submit' with detailed stats
        and suggested CLI command: uv run python main.py approve-submit <alpha_id>.
        """
        cmd = f"uv run python main.py approve-submit {alpha_id}"

        if metrics is None:
            metrics = {}
        sh = sharpe if sharpe is not None else metrics.get("sharpe")
        to = turnover if turnover is not None else metrics.get("turnover")
        fit = fitness if fitness is not None else metrics.get("fitness")
        ret = (
            returns
            if returns is not None
            else (
                pnl if pnl is not None else metrics.get("returns", metrics.get("pnl"))
            )
        )

        if autonomous_submit_enabled:
            title = "Alpha Submitted Automatically"
            status = "SUBMITTED"
            event_type = "ALPHA_SUBMITTED_AUTOMATICALLY"
            message = (
                f"Alpha {alpha_id} passed preflight and was submitted automatically."
            )
        else:
            title = "Alpha Ready for Submit"
            status = "PENDING_APPROVAL"
            event_type = "ALPHA_READY_FOR_SUBMIT"
            message = (
                f"Alpha {alpha_id} passed preflight checklist and is ready for submission.\n"
                f"Approve 1-click CLI command: {cmd}"
            )

        summary_dict = (
            preflight_result.summary
            if isinstance(preflight_result, PreflightResult)
            else (preflight_result if isinstance(preflight_result, dict) else None)
        )

        payload: dict[str, Any] = {
            "title": title,
            "created_at": datetime.now(timezone.utc).isoformat(),
            "run_id": run_id,
            "alpha_id": alpha_id,
            "status": status,
            "event_type": event_type,
            "autonomous_submit_enabled": autonomous_submit_enabled,
            "message": message,
            "suggested_command": cmd,
            "details": {
                "sharpe": sh,
                "pnl": ret,
                "returns": ret,
                "turnover": to,
                "fitness": fit,
                "expression": expression,
            },
        }
        if summary_dict is not None:
            payload["preflight_summary"] = summary_dict

        if self.sink is not None:
            self.sink.emit(
                run_id=run_id,
                status=status,
                event_type=event_type,
                candidate_id=alpha_id,
            )

        if self.webhook_url:
            self.send_webhook(payload)

        return payload
