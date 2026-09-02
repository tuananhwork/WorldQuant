"""Unit tests for scripts.async_brain_runner."""

from __future__ import annotations

import httpx

from scripts.async_brain_runner import (
    AsyncBrainRunner,
)


def test_runner_initialization() -> None:
    runner = AsyncBrainRunner(concurrency=4, poll_timeout=90.0, submit_delay_seconds=30.0)
    assert runner.concurrency == 4
    assert runner.poll_timeout == 90.0
    assert runner.submit_delay_seconds == 30.0


def test_normalize_settings() -> None:
    runner = AsyncBrainRunner()
    norm = runner._normalize_settings({"decay": 10, "region": "EUR"})
    assert norm["region"] == "EUR"
    assert norm["decay"] == 10
    assert norm["instrumentType"] == "EQUITY"
    assert norm["universe"] == "TOP3000"


def test_parse_rejection_data_self_correlation() -> None:
    runner = AsyncBrainRunner()
    fake_resp = httpx.Response(
        403,
        json={
            "message": "Self correlation check failed",
            "checks": [
                {
                    "name": "SELF_CORRELATION",
                    "result": "FAIL",
                    "value": 0.743,
                }
            ],
            "selfCorrelated": {
                "records": [
                    [
                        "P07K2WdL",
                        None,
                        "EQUITY",
                        "USA",
                        "TOP3000",
                        0.743,
                        1.92,
                        1.15,
                    ]
                ]
            },
        },
    )

    rejections, self_corr = runner._parse_rejection_data(fake_resp, "ALPHA123", "rank(close)")
    assert any("SELF_CORRELATION" in r for r in rejections)
    assert any("P07K2WdL" in r for r in rejections)
    assert "P07K2WdL" in self_corr
    assert self_corr["P07K2WdL"]["correlation"] == 0.743
    assert self_corr["P07K2WdL"]["sharpe"] == 1.92


def test_parse_rejection_data_check_failures() -> None:
    runner = AsyncBrainRunner()
    fake_resp = httpx.Response(
        400,
        json={
            "is": {
                "checks": [
                    {"name": "LOW_SHARPE", "result": "FAIL", "value": -1.2, "limit": 1.25},
                    {"name": "HIGH_TURNOVER", "result": "FAIL", "value": 0.8, "limit": 0.7},
                ]
            }
        },
    )

    rejections, _ = runner._parse_rejection_data(fake_resp, "ALPHA123")
    assert len(rejections) == 2
    assert "CHECK_FAILED: LOW_SHARPE (value = -1.2000) [limit = 1.25]" in rejections
    assert "CHECK_FAILED: HIGH_TURNOVER (value = 0.8000) [limit = 0.7]" in rejections


def test_extract_simulation_rejections() -> None:
    runner = AsyncBrainRunner()
    checks = [
        {"name": "LOW_FITNESS", "result": "FAIL", "value": 0.2, "min": 1.0},
        {"name": "PROFIT_CHECK", "result": "PASS", "value": 0.05},
    ]
    rejections = runner._extract_simulation_rejections(checks, {"sharpe": 0.5})
    assert len(rejections) == 1
    assert "CHECK_FAILED: LOW_FITNESS (value = 0.2000) [limit = 1.0]" in rejections
