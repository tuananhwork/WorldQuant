"""Unit tests for Simulation Node, Strict AST Preflight Validator Enforcement, and Telemetry Normalization (AC-1 to AC-5)."""

from __future__ import annotations

from brain_research.agents.evaluation_agent import EvaluationAgent
from brain_research.application.ast_validator import (
    StrictAstPreflightValidator,
)
from brain_research.application.tracing import (
    _extract_node_output_summary,
)
from brain_research.domain.alpha import CatalogField, default_catalog
from brain_research.domain.evaluation import EvaluationPolicy, evaluate_simulation
from brain_research.domain.models import (
    AlphaCandidate,
    CandidateStatus,
)
from brain_research.graph.autonomous import (
    GraphStateModel,
    _simulation_semantic_errors,
)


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
    assert any(
        "bucket" in err.lower() and "discrete buckets" in err.lower() for err in errors
    )

    # Valid bucket call should pass
    valid_bucket = "bucket(rank(close), 5)"
    is_valid_ok, errors_ok = validator.validate_expression(valid_bucket)
    assert is_valid_ok is True
    assert len(errors_ok) == 0


def test_ac1_group_operator_invalid_grouping_field_blocked_locally():
    """AC-1: group_rank with continuous field as group (e.g. volume or non-group field) must be rejected locally."""
    invalid_group_expr = "group_rank(returns, volume)"
    validator = StrictAstPreflightValidator()
    is_valid, errors = validator.validate_expression(invalid_group_expr)

    assert is_valid is False
    assert any(
        "group_rank" in err
        and "volume" in err
        and "group classification field" in err.lower()
        for err in errors
    )

    # Valid group field (e.g. subindustry, sector, industry, market) should pass
    valid_group_expr = "group_rank(returns, subindustry)"
    is_valid_ok, errors_ok = validator.validate_expression(valid_group_expr)
    assert is_valid_ok is True
    assert len(errors_ok) == 0


def test_ac1_group_field_cannot_be_used_as_numeric_or_logical_input():
    """Live catalogs may omit unit strings, but data_type=group remains strict."""
    catalog = default_catalog().model_copy(deep=True)
    catalog.fields.append(
        CatalogField(
            name="snt_social_value_fast_d1",
            category="Social Media",
            data_type="matrix",
            unit=None,
        )
    )
    validator = StrictAstPreflightValidator(catalog)

    for invalid_expr in (
        "and(add(snt_social_value_fast_d1,volume),subindustry)",
        "bucket(add(snt_social_value_fast_d1,volume),subindustry)",
        "equal(returns,subindustry)",
    ):
        is_valid, errors = validator.validate_expression(invalid_expr)

        assert is_valid is False
        assert any("Group input" in error for error in errors)


def test_ac1_bucket_count_must_be_numeric():
    """AC-1: a field cannot be sent as bucket's numeric bucket-count argument."""
    validator = StrictAstPreflightValidator()
    is_valid, errors = validator.validate_expression("bucket(rank(returns), adv20)")

    assert is_valid is False
    assert any("bucket count" in error for error in errors)


def test_ac2_simulation_semantic_errors_blocks_graph_dispatch():
    """AC-2: _simulation_semantic_errors in autonomous graph catches invalid AST before simulation node dispatch."""
    state = GraphStateModel(
        run_id="test-run",
        iteration_id="test-iter-1",
        candidate=AlphaCandidate(
            candidate_id="cand-1",
            expression="group_rank(returns, volume)",
            fingerprint="fp1",
            status=CandidateStatus.GENERATED,
        ),
    )

    errors = _simulation_semantic_errors(state)
    assert len(errors) > 0
    assert any("group classification field" in err.lower() for err in errors)


def test_ac3_in_sample_only_simulation_does_not_fail_synthetic_test_sharpe():
    """AC-3: In-Sample only simulation evaluation without explicit holdout does not produce synthetic test failures."""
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
        metrics={
            "sharpe": 1.50,
            "fitness": 1.20,
            "turnover": 0.25,
            "drawdown": 0.15,
            "margin": 0.0003,
        },
        policy=policy,
    )

    assert decision.passed is True
    assert len(decision.rejection_reasons) == 0


def test_ac4_rejection_reasons_deduplication():
    """AC-4: Rejection reasons list contains no duplicate entries."""
    policy = EvaluationPolicy(
        version="v1-strict",
        min_sharpe=1.25,
        min_fitness=1.0,
        enforce_wq_checks=True,
    )

    sim_metrics = {
        "sharpe": 0.23,
        "fitness": 0.05,
        "turnover": 0.59,
        "drawdown": 0.25,
        "weight_concentration": 0.35,
    }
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


def test_ac5_telemetry_drawdown_mapping_fixed():
    """AC-5: Tracing telemetry extracts drawdown properly without returning null."""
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
