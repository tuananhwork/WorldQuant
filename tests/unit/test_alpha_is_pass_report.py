"""Every alpha that clears the in-sample thresholds is reported with its self-correlation."""

from __future__ import annotations

from brain_research.application.alpha_pass_report import is_pass_payload
from brain_research.domain.models_execution import EvaluationDecision
from brain_research.domain.run_events import format_progress_line

LIMIT = 0.70


def _decision(
    *, passed: bool, reasons: list[str] | None = None, **scorecard: float
) -> EvaluationDecision:
    return EvaluationDecision(
        candidate_id="cand-1",
        policy_version="policy-test",
        passed=passed,
        scorecard={"sharpe": 1.75, "fitness": 1.42, "turnover": 0.09, **scorecard},
        rejection_reasons=reasons or [],
    )


def test_passing_alpha_reports_self_correlation_against_the_limit() -> None:
    payload = is_pass_payload(
        _decision(passed=True, self_correlation=0.4564), "alpha-1", LIMIT
    )

    assert payload["alpha_id"] == "alpha-1"
    assert payload["self_correlation"] == 0.4564
    assert payload["self_correlation_limit"] == LIMIT
    assert payload["self_correlation_status"] == "PASS"
    assert payload["passed"] is True


def test_passing_alpha_without_a_platform_value_is_flagged_unavailable() -> None:
    payload = is_pass_payload(_decision(passed=True), "alpha-1", LIMIT)

    assert payload["self_correlation_status"] == "UNAVAILABLE"
    assert "self_correlation" not in payload


def test_alpha_failing_only_on_self_correlation_is_still_reported() -> None:
    payload = is_pass_payload(
        _decision(
            passed=False,
            reasons=["WQ_CHECK_FAILED:SELF_CORRELATION (score=0.83)"],
            self_correlation=0.83,
        ),
        "alpha-2",
        LIMIT,
    )

    assert payload["self_correlation_status"] == "FAIL"
    assert payload["self_correlation"] == 0.83
    assert payload["passed"] is False


def test_alpha_failing_thresholds_is_not_an_in_sample_pass() -> None:
    payload = is_pass_payload(
        _decision(passed=False, reasons=["THRESHOLD_FAILED:sharpe"]), "alpha-3", LIMIT
    )

    assert payload == {}


def test_progress_line_shows_the_self_correlation_of_a_passing_alpha() -> None:
    payload = is_pass_payload(
        _decision(passed=True, self_correlation=0.4564), "alpha-1", LIMIT
    )

    line = format_progress_line("run-abc", "evaluate", "EVALUATION_COMPLETED", payload)

    assert "self_correlation=0.4564" in line
    assert "self_correlation_status=PASS" in line
    assert "alpha_id=alpha-1" in line


def test_refresh_fills_only_alphas_missing_a_self_correlation() -> None:
    from unittest.mock import MagicMock

    from brain_research.application.alpha_pass_report import (
        refresh_missing_self_correlation,
    )

    browser = MagicMock()
    browser.fetch_alpha_check.return_value = {
        "SELF_CORRELATION": {
            "name": "SELF_CORRELATION",
            "result": "PASS",
            "value": 0.4564,
        }
    }
    items = [
        {
            "alpha_id": "known",
            "self_correlation": 0.3,
            "self_correlation_status": "KNOWN",
        },
        {
            "alpha_id": "missing",
            "self_correlation": None,
            "self_correlation_status": "UNAVAILABLE",
        },
        {
            "alpha_id": None,
            "self_correlation": None,
            "self_correlation_status": "UNAVAILABLE",
        },
    ]

    refresh_missing_self_correlation(browser, items)

    browser.fetch_alpha_check.assert_called_once_with("missing")
    assert items[0]["self_correlation"] == 0.3
    assert items[1]["self_correlation"] == 0.4564
    assert items[1]["self_correlation_status"] == "LIVE"
    assert items[2]["self_correlation"] is None


def test_refresh_keeps_an_alpha_unavailable_when_the_platform_has_no_answer() -> None:
    from unittest.mock import MagicMock

    from brain_research.application.alpha_pass_report import (
        refresh_missing_self_correlation,
    )

    browser = MagicMock()
    browser.fetch_alpha_check.return_value = {}
    items = [
        {
            "alpha_id": "missing",
            "self_correlation": None,
            "self_correlation_status": "UNAVAILABLE",
        }
    ]

    refresh_missing_self_correlation(browser, items)

    assert items[0]["self_correlation"] is None
    assert items[0]["self_correlation_status"] == "UNAVAILABLE"
