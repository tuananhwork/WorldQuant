"""Unit tests for Sub-Universe Stabilization Engine."""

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
    returns valid wrapped expressions such as group_rank(rank(close / open), sector)
    and multiply(rank(close / open), log(volume)).
    """
    stabilizer = SubUniverseStabilizer()
    expr = "rank(close / open)"
    variants = stabilizer.generate_stabilized_variants(expr)

    assert len(variants) >= 2
    assert "group_rank(rank(close/open),sector)" in variants
    assert "multiply(rank(close/open),log(volume))" in variants


def test_evaluator_detects_low_sub_universe_sharpe_remediation_plan():
    """Test 2: Simulation result with LOW_SUB_UNIVERSE_SHARPE warning/metric -> Evaluator
    correctly identifies risk, sets status NEEDS_STABILIZATION, and proposes correct
    Stabilization Remediation Plan.
    """
    evaluator = Evaluator()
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
    assert len(decision.remediation_variants) >= 2
    assert "group_rank(rank(close/open),sector)" in decision.remediation_variants
    assert "multiply(rank(close/open),log(volume))" in decision.remediation_variants


def test_stabilized_variants_pass_ast_validation():
    """Test 3: Ensure syntax of all generated wrapped variants passes AST validation
    without raising syntax or validation errors.
    """
    catalog = default_catalog()
    compiler = ExpressionCompiler(catalog)
    stabilizer = SubUniverseStabilizer(catalog)

    test_expressions = [
        "rank(close / open)",
        "ts_decay_linear(returns, 10)",
        "divide(close - open, high - low)",
        "group_rank(close, sector)",
    ]

    for expr in test_expressions:
        variants = stabilizer.generate_stabilized_variants(expr)
        assert len(variants) >= 1
        for var in variants:
            validation = compiler.validate(var)
            assert (
                validation.valid is True
            ), f"Variant '{var}' failed validation: {validation.error_reason}"


def test_evaluator_detects_concentrated_weight_risk():
    """Test detection of CONCENTRATED_WEIGHT risk."""
    evaluator = Evaluator()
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
    assert len(decision.remediation_variants) > 0


def test_remediate_stabilization_candidate_agent_flow():
    """Test EvaluationAgent.remediate_stabilization_candidate simulates variants and selects best."""
    policy = EvaluationPolicy(version="v1", min_sharpe=1.25)
    agent = EvaluationAgent(policy=policy)
    expr = "rank(close / open)"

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
        expression=expr, simulation_fn=mock_sim, min_sub_universe_sharpe=0.50
    )

    assert best_var is not None
    assert "group_rank" in best_var
    assert len(sim_results) >= 2
