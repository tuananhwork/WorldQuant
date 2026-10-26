"""Unit tests for feedback integrity and evaluation risk separation (Finding A1)."""

from __future__ import annotations

from brain_research.application.analysis import detect_sub_universe_risk


def test_detect_sub_universe_risk_all_pass_returns_no_risk() -> None:
    """Test detect_sub_universe_risk with checks passing returns has_risk=False.

    Exact reproduction from audit finding A1:
    detect_sub_universe_risk({"checks": [
        {"name": "CONCENTRATED_WEIGHT", "result": "PASS"},
        {"name": "LOW_SUB_UNIVERSE_SHARPE", "result": "PASS"},
    ]})
    """
    sim_result = {
        "checks": [
            {"name": "CONCENTRATED_WEIGHT", "result": "PASS"},
            {"name": "LOW_SUB_UNIVERSE_SHARPE", "result": "PASS"},
        ]
    }
    summary = detect_sub_universe_risk(sim_result)
    assert summary.has_risk is False
    assert summary.low_sub_universe_sharpe is False
    assert summary.concentrated_weight is False
    assert summary.risk_reasons == []


def test_detect_sub_universe_risk_various_pass_statuses_return_no_risk() -> None:
    """Test that PASS, PASSED, and OK statuses do not trigger risk."""
    sim_result = {
        "checks": [
            {"name": "CONCENTRATED_WEIGHT", "status": "PASSED"},
            {"name": "LOW_SUB_UNIVERSE_SHARPE", "status": "OK"},
        ]
    }
    summary = detect_sub_universe_risk(sim_result)
    assert summary.has_risk is False
    assert summary.low_sub_universe_sharpe is False
    assert summary.concentrated_weight is False
    assert summary.risk_reasons == []


def test_detect_sub_universe_risk_string_checks_pass_and_fail() -> None:
    """Test string check parsing: PASS strings ignored, FAIL strings captured."""
    # PASS string checks
    sim_result_pass = {
        "checks": [
            "CONCENTRATED_WEIGHT:PASS",
            "PASS:LOW_SUB_UNIVERSE_SHARPE",
        ]
    }
    summary_pass = detect_sub_universe_risk(sim_result_pass)
    assert summary_pass.has_risk is False
    assert summary_pass.risk_reasons == []

    # FAIL string checks
    sim_result_fail = {
        "checks": [
            "WQ_CHECK_FAILED:CONCENTRATED_WEIGHT",
            "FAIL:LOW_SUB_UNIVERSE_SHARPE",
        ]
    }
    summary_fail = detect_sub_universe_risk(sim_result_fail)
    assert summary_fail.has_risk is True
    assert summary_fail.concentrated_weight is True
    assert summary_fail.low_sub_universe_sharpe is True
    assert "CONCENTRATED_WEIGHT" in summary_fail.risk_reasons
    assert "LOW_SUB_UNIVERSE_SHARPE" in summary_fail.risk_reasons


def test_detect_sub_universe_risk_fail_checks_trigger_risk() -> None:
    """Test that checks with FAIL or FAILED correctly trigger has_risk=True."""
    # Concentrated weight fail only
    sim_cw = {
        "checks": [
            {"name": "CONCENTRATED_WEIGHT", "result": "FAIL"},
            {"name": "LOW_SUB_UNIVERSE_SHARPE", "result": "PASS"},
        ]
    }
    summary_cw = detect_sub_universe_risk(sim_cw)
    assert summary_cw.has_risk is True
    assert summary_cw.concentrated_weight is True
    assert summary_cw.low_sub_universe_sharpe is False
    assert summary_cw.risk_reasons == ["CONCENTRATED_WEIGHT"]

    # Low sub-universe sharpe fail only
    sim_su = {
        "checks": [
            {"name": "CONCENTRATED_WEIGHT", "result": "PASS"},
            {"name": "LOW_SUB_UNIVERSE_SHARPE", "result": "FAILED"},
        ]
    }
    summary_su = detect_sub_universe_risk(sim_su)
    assert summary_su.has_risk is True
    assert summary_su.concentrated_weight is False
    assert summary_su.low_sub_universe_sharpe is True
    assert summary_su.risk_reasons == ["LOW_SUB_UNIVERSE_SHARPE"]

    # Both fail
    sim_both = {
        "checks": [
            {"name": "CONCENTRATED_WEIGHT", "result": "FAIL"},
            {"name": "LOW_SUB_UNIVERSE_SHARPE", "result": "ERROR"},
        ]
    }
    summary_both = detect_sub_universe_risk(sim_both)
    assert summary_both.has_risk is True
    assert summary_both.concentrated_weight is True
    assert summary_both.low_sub_universe_sharpe is True
    assert set(summary_both.risk_reasons) == {
        "CONCENTRATED_WEIGHT",
        "LOW_SUB_UNIVERSE_SHARPE",
    }


def test_detect_sub_universe_risk_metric_threshold_breach_triggers_risk() -> None:
    """Test that metric threshold breaches trigger risk even if checks list is empty."""
    sim_metrics = {
        "metrics": {
            "sub_universe_sharpe": -0.55,  # < -0.40 threshold
            "weight_concentration": 0.35,  # > 0.20 threshold
        },
        "checks": [],
    }
    summary = detect_sub_universe_risk(sim_metrics)
    assert summary.has_risk is True
    assert summary.low_sub_universe_sharpe is True
    assert summary.concentrated_weight is True
    assert set(summary.risk_reasons) == {
        "LOW_SUB_UNIVERSE_SHARPE",
        "CONCENTRATED_WEIGHT",
    }
