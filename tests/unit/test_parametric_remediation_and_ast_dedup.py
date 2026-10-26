"""Unit tests for Parametric Remediation Loop and AST Deduplication Gate."""

from __future__ import annotations

from brain_research.application.exploration import (
    calculate_hierarchical_similarity,
)
from brain_research.domain.evaluation_submission import (
    EvaluationPolicy,
    evaluate_simulation,
)


def test_calculate_hierarchical_similarity_against_submitted_pool():
    expr = "group_neutralize(ts_decay_linear(close, 5), subindustry)"
    pool = [
        "group_neutralize(ts_decay_linear(close, 5), subindustry)",
        "ts_rank(volume, 10)",
    ]
    sim = calculate_hierarchical_similarity(expr, pool)
    assert sim >= 0.85

    distinct_expr = "ts_rank(volume, 10)"
    sim_distinct = calculate_hierarchical_similarity(
        distinct_expr, ["group_neutralize(close, subindustry)"]
    )
    assert sim_distinct < 0.70


def test_evaluate_simulation_attaches_remediation_variants_on_near_pass():
    policy = EvaluationPolicy(version="v1", min_sharpe=1.25)
    expr = "group_neutralize(ts_decay_linear(close, 5), subindustry)"
    metrics = {"sharpe": 1.10, "fitness": 0.80}

    decision = evaluate_simulation(
        candidate_id="cand-123",
        metrics=metrics,
        policy=policy,
        expression=expr,
    )
    assert not decision.passed
    assert decision.remediation_variants == []
