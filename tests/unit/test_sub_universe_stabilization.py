"""Unit tests for Sub-Universe Stabilization Engine under Pure-LLM Formula Sovereignty."""

from __future__ import annotations

from brain_research.agents.evaluation_agent import EvaluationAgent
from brain_research.application.evaluator import Evaluator
from brain_research.domain.alpha import ExpressionCompiler, default_catalog
from brain_research.domain.evaluation import EvaluationPolicy
from brain_research.domain.models import (
    CandidateStatus,
    ExecutionMode,
    ExternalOperationStatus,
    SimulationResult,
)
from brain_research.domain.transformations import SubUniverseStabilizer


def test_stabilizer_generate_variants_single_expression():
    """Test 1: Single expression rank(close / open) -> generate_stabilized_variants
    fails closed (returns []) without explicit LLM candidates to prevent hardcoding.
    """
    stabilizer = SubUniverseStabilizer(catalog=default_catalog())
    expr = "rank(close / open)"
    variants = stabilizer.generate_stabilized_variants(expr, explicit_candidates=None)
    assert variants == [], "Must not fabricate hardcoded formula templates"

    # With explicit candidates
    explicit = ["group_neutralize(rank(close / open), subindustry)"]
    valid = stabilizer.generate_stabilized_variants(expr, explicit_candidates=explicit)
    assert len(valid) == 1


def test_evaluator_detects_low_sub_universe_sharpe_remediation_plan():
    """Test 2: Simulation result with LOW_SUB_UNIVERSE_SHARPE warning/metric -> Evaluator
    correctly identifies risk, sets status NEEDS_STABILIZATION, and logs diagnostic rejection reasons.
    """
    evaluator = Evaluator(catalog=default_catalog())
    sim_result = SimulationResult(
        operation_key="op_su_001",
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.REAL,
        candidate_id="alpha_su_001",
        expression="rank(close / open)",
        metrics={"sharpe": 1.30, "fitness": 1.10, "sub_universe_sharpe": -0.55},
        checks=[{"name": "LOW_SUB_UNIVERSE_SHARPE", "result": "FAIL"}],
    )

    decision = evaluator.evaluate_alpha(sim_result, expression="rank(close / open)")

    assert decision.status == CandidateStatus.NEEDS_STABILIZATION
    assert decision.passed is False
    assert "LOW_SUB_UNIVERSE_SHARPE" in decision.rejection_reasons
    assert decision.risk_summary is not None
    assert decision.risk_summary.has_risk is True
    assert decision.risk_summary.low_sub_universe_sharpe is True
    # Zero deterministic templates injected
    assert decision.remediation_variants == []


def test_stabilized_variants_pass_ast_validation():
    """Test 3: Ensure syntax of helper wrapping methods passes AST validation."""
    catalog = default_catalog()
    compiler = ExpressionCompiler(catalog)
    stabilizer = SubUniverseStabilizer(catalog=catalog)

    test_expressions = [
        "rank(close / open)",
        "ts_decay_linear(returns, 10)",
        "group_rank(close, sector)",
    ]

    for expr in test_expressions:
        variants = [
            stabilizer.apply_liquidity_weighting(expr),
            stabilizer.apply_group_neutralization(expr),
        ]
        assert len(variants) >= 1
        for var in variants:
            validation = compiler.validate(var)
            assert validation.valid is True, (
                f"Variant '{var}' failed validation: {validation.errors}"
            )


def test_evaluator_detects_concentrated_weight_risk():
    """Test detection of CONCENTRATED_WEIGHT risk without fabricating formula templates."""
    evaluator = Evaluator(catalog=default_catalog())
    sim_result = {
        "candidate_id": "alpha_conc_002",
        "expression": "rank(close)",
        "metrics": {"sharpe": 1.4, "fitness": 1.2, "weight_concentration": 0.35},
        "checks": [{"name": "CONCENTRATED_WEIGHT", "result": "FAIL"}],
    }

    decision = evaluator.evaluate_alpha(sim_result, expression="rank(close)")

    assert decision.status == CandidateStatus.NEEDS_STABILIZATION
    assert "CONCENTRATED_WEIGHT" in decision.rejection_reasons
    assert decision.risk_summary is not None
    assert decision.risk_summary.concentrated_weight is True
    assert decision.remediation_variants == []


def test_remediate_stabilization_candidate_agent_flow():
    """Test EvaluationAgent.remediate_stabilization_candidate with explicit candidates."""
    policy = EvaluationPolicy(version="v1", min_sharpe=1.25)
    agent = EvaluationAgent(policy=policy, catalog=default_catalog())
    expr = "rank(close / open)"
    explicit_vars = [
        "group_neutralize(rank(close / open), subindustry)",
        "group_neutralize(group_rank(close / open, subindustry), sector)",
    ]

    def mock_sim(v: str) -> SimulationResult:
        su_sharpe = 0.65 if "group_rank" in v else 0.20
        return SimulationResult(
            operation_key="op_mock",
            status=ExternalOperationStatus.SUCCEEDED,
            execution_mode=ExecutionMode.REAL,
            candidate_id="mock",
            metrics={"sharpe": 1.5, "sub_universe_sharpe": su_sharpe},
        )

    best_var, sim_results = agent.remediate_stabilization_candidate(
        expression=expr,
        simulation_fn=mock_sim,
        min_sub_universe_sharpe=0.50,
        explicit_candidates=explicit_vars,
    )

    assert best_var is not None
    assert len(sim_results) == 2
