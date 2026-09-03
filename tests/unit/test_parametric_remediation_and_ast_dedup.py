"""Unit tests for Parametric Remediation Loop and AST Deduplication Gate."""

from __future__ import annotations

from brain_research.application.exploration import (
    calculate_hierarchical_similarity,
    compress_evidence,
)
from brain_research.domain.evaluation import (
    EvaluationPolicy,
    evaluate_simulation,
    remediate_near_pass_candidate,
)
from brain_research.domain.transformations import TransformationLibrary


def test_remediate_near_pass_candidate_returns_empty_when_not_near_pass():
    expr = "group_neutralize(ts_decay_linear(close, 5), subindustry)"
    metrics = {"sharpe": 0.50, "fitness": 0.40}
    variants = remediate_near_pass_candidate(expr, metrics)
    assert variants == []


def test_remediate_near_pass_candidate_generates_variants_for_sharpe_near_pass():
    expr = "group_neutralize(ts_decay_linear(close, 5), subindustry)"
    metrics = {"sharpe": 1.15, "fitness": 0.60}
    variants = remediate_near_pass_candidate(expr, metrics)
    assert len(variants) > 0

    # 1. Decay window variants
    assert any("3" in v or "12" in v for v in variants if "ts_decay_linear" in v)

    # 2. Neutralization adjustment ('subindustry' -> 'industry')
    assert any("industry" in v for v in variants)

    # 3. group_rank wrappers
    assert any("group_rank" in v for v in variants)

    # 4. Non-linear transformations (rank, scale, ts_rank)
    assert any(v.startswith("rank(") or v.startswith("scale(") or v.startswith("ts_rank(") for v in variants)


def test_remediate_near_pass_candidate_generates_variants_for_fitness_near_pass():
    expr = "ts_decay_linear(open, 10)"
    metrics = {"sharpe": 0.80, "fitness": 0.85}
    variants = remediate_near_pass_candidate(expr, metrics)
    assert len(variants) > 0

    # Neutralization wrappers
    assert any("group_neutralize" in v for v in variants)
    # Decay window variations
    assert any("3" in v or "15" in v for v in variants if "ts_decay_linear" in v)


def test_transformation_library_remediate_near_pass_candidate_method():
    lib = TransformationLibrary()
    expr = "group_neutralize(ts_decay_linear(returns, 5), subindustry)"
    metrics = {"sharpe": 1.10}
    variants = lib.remediate_near_pass_candidate(expr, metrics)
    assert len(variants) > 0


def test_calculate_hierarchical_similarity_against_submitted_pool():
    expr = "group_neutralize(ts_decay_linear(close, 5), subindustry)"
    pool = [
        "group_neutralize(ts_decay_linear(close, 5), subindustry)",
        "ts_rank(volume, 10)",
    ]
    sim = calculate_hierarchical_similarity(expr, pool)
    assert sim >= 0.85

    distinct_expr = "ts_rank(volume, 10)"
    sim_distinct = calculate_hierarchical_similarity(distinct_expr, ["group_neutralize(close, subindustry)"])
    assert sim_distinct < 0.70


def test_compress_evidence_filters_submitted_alpha_pool():
    cand1 = {"expression": "group_neutralize(ts_decay_linear(close, 5), subindustry)", "sharpe": 1.50}
    cand2 = {"expression": "ts_rank(volume, 10)", "sharpe": 1.20}

    discovery_pool = [cand1, cand2]
    submitted_pool = ["group_neutralize(ts_decay_linear(close, 5), subindustry)"]

    compressed = compress_evidence(discovery_pool, submitted_pool=submitted_pool, submitted_similarity_threshold=0.70)

    # cand1 has high similarity (>= 0.70) to submitted_pool and should be filtered out
    exprs = [item["expression"] for item in compressed]
    assert "group_neutralize(ts_decay_linear(close, 5), subindustry)" not in exprs
    assert "ts_rank(volume, 10)" in exprs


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
    assert len(decision.remediation_variants) > 0
