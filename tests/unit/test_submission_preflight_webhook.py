"""Unit tests for SubmissionPreflightChecker, NotificationManager, and approve-submit CLI command."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from brain_research.application.notifications import (
    LocalNotificationSink,
    NotificationManager,
)
from brain_research.application.submission import (
    SubmissionPreflightChecker,
)
from brain_research.domain.models import SubmissionRecord, SubmissionStatus
from main import _approve_submit, build_parser


def test_preflight_check1_sharpe_is_fails() -> None:
    """Test case 1: Alpha with In-Sample Sharpe = 1.0 (< 1.25) fails CHECK 1."""
    checker = SubmissionPreflightChecker()
    metrics = {
        "sharpe": 1.0,
        "oos_sharpe": 1.2,
        "turnover": 0.25,
        "fitness": 1.5,
    }
    result = checker.check(metrics=metrics, self_correlation=0.1)

    assert result.passed is False
    assert result.summary["check_1_is_sharpe"]["passed"] is False
    assert result.summary["check_1_is_sharpe"]["value"] == 1.0
    assert result.summary["check_1_is_sharpe"]["threshold"] == 1.25

    assert result.summary["check_2_oos_sharpe"]["passed"] is True
    assert result.summary["check_3_turnover"]["passed"] is True
    assert result.summary["check_4_fitness"]["passed"] is True
    assert result.summary["check_5_self_correlation"]["passed"] is True


def test_preflight_all_checks_pass_and_notification(tmp_path: Path) -> None:
    """Test case 2: Alpha meets all 5 checks -> Preflight passes and produces valid notification payload."""
    checker = SubmissionPreflightChecker()
    metrics = {
        "sharpe": 1.5,
        "oos_sharpe": 1.2,
        "turnover": 0.25,
        "fitness": 1.5,
    }
    result = checker.check(metrics=metrics, self_correlation=0.15)

    assert result.passed is True
    for check_info in result.summary.values():
        assert check_info["passed"] is True

    sink_file = tmp_path / "notifications.jsonl"
    sink = LocalNotificationSink(sink_file)
    manager = NotificationManager(webhook_url="https://example.com/webhook", sink=sink)

    with patch.object(manager, "send_webhook", return_value=True) as mock_webhook:
        payload_manual = manager.notify_preflight_passed(
            run_id="run-001",
            alpha_id="ALPHA-101",
            expression="rank(close)",
            metrics=metrics,
            autonomous_submit_enabled=False,
            preflight_result=result,
        )

        assert payload_manual["status"] == "PENDING_APPROVAL"
        assert payload_manual["event_type"] == "ALPHA_READY_FOR_SUBMIT"
        assert (
            "uv run python main.py approve-submit ALPHA-101"
            in payload_manual["suggested_command"]
        )
        assert payload_manual["details"]["sharpe"] == 1.5
        assert payload_manual["details"]["turnover"] == 0.25
        assert payload_manual["details"]["fitness"] == 1.5
        assert payload_manual["details"]["expression"] == "rank(close)"
        assert mock_webhook.called

    with patch.object(manager, "send_webhook", return_value=True) as mock_webhook:
        payload_auto = manager.notify_preflight_passed(
            run_id="run-002",
            alpha_id="ALPHA-102",
            expression="rank(open)",
            metrics=metrics,
            autonomous_submit_enabled=True,
            preflight_result=result,
        )

        assert payload_auto["status"] == "SUBMITTED"
        assert payload_auto["event_type"] == "ALPHA_SUBMITTED_AUTOMATICALLY"
        assert mock_webhook.called

    assert sink_file.exists()
    sink_lines = sink_file.read_text(encoding="utf-8").strip().splitlines()
    assert len(sink_lines) == 2
    rec1 = json.loads(sink_lines[0])
    assert rec1["candidate_id"] == "ALPHA-101"
    assert rec1["status"] == "PENDING_APPROVAL"
    rec2 = json.loads(sink_lines[1])
    assert rec2["candidate_id"] == "ALPHA-102"
    assert rec2["status"] == "SUBMITTED"


def test_cli_approve_submit_command(capsys: pytest.CaptureFixture[str]) -> None:
    """Test case 3: CLI approve-submit command successfully executes submission state transition."""
    parser = build_parser()
    parsed_pos = parser.parse_args(["approve-submit", "ALPHA-202"])
    assert parsed_pos.alpha_id_pos == "ALPHA-202"

    parsed_opt = parser.parse_args(["approve-submit", "--alpha-id", "ALPHA-202"])
    assert parsed_opt.alpha_id_opt == "ALPHA-202"

    mock_record = SubmissionRecord(
        operation_key="manual-approve-ALPHA-202",
        candidate_id="ALPHA-202",
        candidate_fingerprint="fp-ALPHA-202",
        request_hash="hash123",
        status=SubmissionStatus.SUCCEEDED,
        alpha_id="ALPHA-202",
    )

    with patch("main.AutonomousRunService") as mock_service_cls:
        mock_service = MagicMock()
        mock_service_cls.return_value = mock_service
        with patch(
            "brain_research.application.submission.SubmissionService"
        ) as mock_sub_service_cls:
            mock_sub_service = MagicMock()
            mock_sub_service.submit.return_value = mock_record
            mock_sub_service_cls.return_value = mock_sub_service

            args = argparse.Namespace(alpha_id_pos="ALPHA-202", alpha_id_opt=None)
            exit_code = _approve_submit(args)

            assert exit_code == 0
            captured = capsys.readouterr()
            out_data = json.loads(captured.out.strip())
            assert out_data["alpha_id"] == "ALPHA-202"
            assert out_data["status"] == "SUCCEEDED"
            assert mock_sub_service.submit.called
