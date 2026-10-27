"""Unit tests for SubmissionPreflightChecker, NotificationManager, and approve-submit CLI command."""

from __future__ import annotations

import argparse
import json
from unittest.mock import MagicMock, patch

import pytest

from brain_research.application.submission import (
    SubmissionPreflightChecker,
)
from brain_research.cli.control_commands import _approve_submit
from brain_research.cli.parser import build_parser
from brain_research.domain.models_core import SubmissionStatus
from brain_research.domain.models_execution import SubmissionRecord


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

    with patch(
        "brain_research.cli.control_commands.AutonomousRunService"
    ) as mock_service_cls:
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
