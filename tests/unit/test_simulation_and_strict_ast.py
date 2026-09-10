"""Unit tests for Simulation Node, Strict AST Preflight Validator, and Telemetry Normalization (AC-1 to AC-6)."""

from __future__ import annotations

from brain_research.agents.evaluation_agent import EvaluationAgent
from brain_research.application.ast_validator import (
    StrictAstPreflightValidator,
)
from brain_research.application.tracing import (
    _extract_node_output_summary,
)
from brain_research.domain.evaluation import EvaluationPolicy, evaluate_simulation


def test_ac1_bucket_invalid_3_arguments_blocked_locally():
    """AC-1: bucket(cond, true_val, false_val) must be rejected locally before API dispatch."""
    invalid_expr = (
        "bucket(greater(group_rank(returns,subindustry),0.75),"
        "multiply(group_zscore(close,subindustry),volume),"
        "subtract(group_zscore(close,subindustry),group_zscore(returns,subindustry)))"
    )
    validator = StrictAstPreflightValidator()
    is_valid, errors = validator.validate_expression(invalid_expr)

    assert is_valid is False
    assert any("bucket" in err.lower() and "discrete buckets" in err.lower() for err in errors)

    # Valid bucket call should pass
    valid_bucket = "bucket(rank(close), 5)"
    is_valid_ok, errors_ok = validator.validate_expression(valid_bucket)
    assert is_valid_ok is True
    assert len(errors_ok) == 0


def test_ac2_group_operator_invalid_grouping_field_blocked_locally():
    """AC-2: group_mean with continuous field as group (e.g. volume or non-group field) must be rejected locally."""
    invalid_group_expr = "group_mean(returns, volume)"
    validator = StrictAstPreflightValidator()
    is_valid, errors = validator.validate_expression(invalid_group_expr)

    assert is_valid is False
    assert any("group_mean" in err and "volume" in err and "group classification field" in err for err in errors)

    # Valid group field (e.g. subindustry, sector, industry, market) should pass
    valid_group_expr = "group_mean(returns, subindustry)"
    is_valid_ok, errors_ok = validator.validate_expression(valid_group_expr)
    assert is_valid_ok is True
    assert len(errors_ok) == 0


def test_ac3_telemetry_drawdown_mapping_fixed():
    """AC-3: Tracing telemetry extracts drawdown properly without returning null."""
    sim_result = {
        "status": "RUNNING",
        "simulation": {
            "status": "SUCCEEDED",
            "external_id": "sim-12345",
            "metrics": {
                "sharpe": 1.45,
                "fitness": 1.12,
                "turnover": 0.25,
                "returns": 0.08,
                "margin": 0.00035,
                "drawdown": 0.185,
            },
        },
    }

    # Output summary for both browser_simulate and platform_simulate
    out_summary_browser = _extract_node_output_summary("browser_simulate", sim_result)
    assert out_summary_browser["metrics_summary"]["drawdown"] == 0.185
    assert out_summary_browser["metrics_summary"]["draw_down"] == 0.185
    assert out_summary_browser["metrics_summary"]["sharpe"] == 1.45

    out_summary_platform = _extract_node_output_summary("platform_simulate", sim_result)
    assert out_summary_platform["metrics_summary"]["drawdown"] == 0.185
    assert out_summary_platform["metrics_summary"]["draw_down"] == 0.185


def test_ac4_in_sample_only_simulation_does_not_fail_synthetic_test_sharpe():
    """AC-4: In-Sample only simulation evaluation without explicit holdout does not produce synthetic test failures."""
    policy = EvaluationPolicy(
        version="v1-prod",
        min_sharpe=1.25,
        min_fitness=1.0,
        min_test_sharpe=1.0,
        min_test_fitness=0.8,
    )

    # In-Sample passing simulation metrics (no test/os partition)
    decision = evaluate_simulation(
        candidate_id="cand-is-only",
        metrics={"sharpe": 1.50, "fitness": 1.20, "turnover": 0.25, "drawdown": 0.15, "margin": 0.0003},
        policy=policy,
    )

    assert decision.passed is True
    assert len(decision.rejection_reasons) == 0


def test_ac5_rejection_reasons_deduplication():
    """AC-5: Rejection reasons list contains no duplicate entries."""
    policy = EvaluationPolicy(
        version="v1-strict",
        min_sharpe=1.25,
        min_fitness=1.0,
        enforce_wq_checks=True,
    )

    sim_metrics = {"sharpe": 0.23, "fitness": 0.05, "turnover": 0.59, "drawdown": 0.25, "weight_concentration": 0.35}
    checks = [
        {"name": "CONCENTRATED_WEIGHT", "result": "FAIL"},
        {"name": "LOW_SHARPE", "result": "FAIL"},
        {"name": "LOW_FITNESS", "result": "FAIL"},
    ]

    decision = evaluate_simulation(
        candidate_id="cand-dup-test",
        metrics=sim_metrics,
        policy=policy,
        checks=checks,
    )

    # Check deduplication in decision
    assert len(decision.rejection_reasons) == len(set(decision.rejection_reasons))

    # Check deduplication in agent extraction
    agent = EvaluationAgent(policy=policy)
    extracted = agent.extract_failure_reasons(decision)
    assert len(extracted) == len(set(extracted))


def test_ac6_ts_regression_parameter_validation():
    """AC-6: ts_regression rettype parameter validation."""
    validator = StrictAstPreflightValidator()

    # Invalid rettype (e.g. 5)
    invalid_reg = "ts_regression(returns, volume, 20, 0, 5)"
    is_valid, errors = validator.validate_expression(invalid_reg)
    assert is_valid is False
    assert any("ts_regression rettype parameter must be 0" in err for err in errors)

    # Valid rettype (0, 1, or 2)
    valid_reg = "ts_regression(returns, volume, 20, 0, 0)"
    is_valid_ok, errors_ok = validator.validate_expression(valid_reg)
    assert is_valid_ok is True
    assert len(errors_ok) == 0
