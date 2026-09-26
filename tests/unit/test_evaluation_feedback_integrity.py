"""Unit tests for feedback integrity and evaluation risk separation (Finding A1)."""

from __future__ import annotations

from brain_research.agents.evaluation_agent import EvaluationAgent
from brain_research.application.analysis import detect_sub_universe_risk
from brain_research.domain.evaluation import EvaluationDecision, EvaluationPolicy
from brain_research.domain.models import (
    ExecutionMode,
    ExternalOperationStatus,
    SimulationResult,
)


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


def test_evaluation_agent_extracts_concentrated_weight_and_sub_universe_separately() -> (
    None
):
    """Test that evaluation agent separates SUB_UNIVERSE risk from CONCENTRATED_WEIGHT."""
    agent = EvaluationAgent(policy=EvaluationPolicy(version="v1"))

    # Case 1: Rejection reason has LOW_SUB_UNIVERSE_SHARPE only
    dec_su = EvaluationDecision(
        candidate_id="c-su",
        policy_version="v1",
        passed=False,
        rejection_reasons=["LOW_SUB_UNIVERSE_SHARPE"],
    )
    sim_su = SimulationResult(
        operation_key="op-su",
        candidate_id="c-su",
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.REAL,
        metrics={"sharpe": 1.30, "fitness": 1.10, "sub_universe_sharpe": -0.50},
    )
    reasons_su = agent.extract_failure_reasons(dec_su, sim_su)
    assert "LOW_SUB_UNIVERSE_SHARPE" in reasons_su
    assert "CONCENTRATED_WEIGHT" not in reasons_su

    # Case 2: Rejection reason has CONCENTRATED_WEIGHT only
    dec_cw = EvaluationDecision(
        candidate_id="c-cw",
        policy_version="v1",
        passed=False,
        rejection_reasons=["CONCENTRATED_WEIGHT"],
    )
    sim_cw = SimulationResult(
        operation_key="op-cw",
        candidate_id="c-cw",
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.REAL,
        metrics={"sharpe": 1.30, "fitness": 1.10, "weight_concentration": 0.25},
    )
    reasons_cw = agent.extract_failure_reasons(dec_cw, sim_cw)
    assert "CONCENTRATED_WEIGHT" in reasons_cw
    assert "LOW_SUB_UNIVERSE_SHARPE" not in reasons_cw

    # Case 3: Rejection reason has VARIANCE only -> should NOT trigger CONCENTRATED_WEIGHT
    dec_var = EvaluationDecision(
        candidate_id="c-var",
        policy_version="v1",
        passed=False,
        rejection_reasons=["VARIANCE"],
    )
    sim_var = SimulationResult(
        operation_key="op-var",
        candidate_id="c-var",
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.REAL,
        metrics={"sharpe": 1.30, "fitness": 1.10},
    )
    reasons_var = agent.extract_failure_reasons(dec_var, sim_var)
    assert "CONCENTRATED_WEIGHT" not in reasons_var
    assert "LOW_SUB_UNIVERSE_SHARPE" not in reasons_var
