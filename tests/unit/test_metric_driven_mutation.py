"""Unit tests for metric-driven candidate mutation engine."""

from __future__ import annotations

from brain_research.agents.alpha_agent import apply_metric_remediation
from brain_research.agents.evaluation_agent import EvaluationAgent
from brain_research.application.generation import _build_prior_feedback
from brain_research.domain.alpha import ExpressionCompiler, default_catalog
from brain_research.domain.evaluation import EvaluationPolicy
from brain_research.domain.models import (
    AlphaCandidate,
    CandidateExperiment,
    EvaluationDecision,
    ExecutionMode,
    ExternalOperationStatus,
    SimulationResult,
)
from brain_research.domain.transformations import TransformationLibrary


class DummyGenerator:
    """Mock generator for AlphaAgent tests."""

    def generate(self, packet, **kwargs):
        raise NotImplementedError()


def test_concentrated_weight_mutation() -> None:
    """Test Case 2: Mutation of CONCENTRATED_WEIGHT expression produces group_neutralize or group_rank."""
    expr = "subtract(close, open)"
    reasons = ["CONCENTRATED_WEIGHT"]
    catalog = default_catalog()
    compiler = ExpressionCompiler(catalog)

    # 1. Direct apply_metric_remediation
    explicit = ["group_neutralize(subtract(close, open), subindustry)"]
    remediated = apply_metric_remediation(
        expr,
        reasons,
        catalog=catalog,
        explicit_candidates=explicit,
    )
    assert len(remediated) > 0
    assert all(compiler.validate(r).valid for r in remediated)

    # 2. Via TransformationLibrary: without explicit candidates, fails closed per ADR-91/ADR-98
    library = TransformationLibrary(catalog=catalog)
    lib_remediated = library.apply_metric_remediation(expr, reasons)
    assert lib_remediated == []


def test_low_sharpe_mutation() -> None:
    """Mutation of LOW_SHARPE expression produces combinations with medium term signals."""
    expr = "subtract(close, open)"
    reasons = ["LOW_SHARPE"]
    catalog = default_catalog()
    compiler = ExpressionCompiler(catalog)

    explicit = [
        "add(subtract(close, open), ts_rank(close, 20))",
        "multiply(subtract(close, open), ts_zscore(returns, 10))",
    ]
    remediated = apply_metric_remediation(
        expr,
        reasons,
        catalog=catalog,
        explicit_candidates=explicit,
    )
    assert len(remediated) > 0
    assert all(compiler.validate(r).valid for r in remediated)


def test_evaluation_agent_extract_failure_reasons() -> None:
    """Test EvaluationAgent extraction of standardized failure codes."""
    policy = EvaluationPolicy(version="v1", min_sharpe=1.25, max_turnover=0.70)
    eval_agent = EvaluationAgent(policy=policy)

    sim = SimulationResult(
        operation_key="op-1",
        candidate_id="cand-1",
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.SIMULATED,
        metrics={"sharpe": 0.8, "turnover": 0.85, "fitness": 0.5},
        checks=[{"name": "CONCENTRATED_WEIGHT", "result": "FAIL"}],
    )

    decision = eval_agent.evaluate(candidate_id="cand-1", simulation=sim)
    reasons = eval_agent.extract_failure_reasons(decision, sim)

    assert "HIGH_TURNOVER" in reasons
    assert "LOW_SHARPE" in reasons
    assert "CONCENTRATED_WEIGHT" in reasons


def test_feedback_loop_prompt_generation() -> None:
    """Test Context Prompt feedback generation for high turnover and concentrated weight."""
    sim = SimulationResult(
        operation_key="op-1",
        candidate_id="cand-1",
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.SIMULATED,
        metrics={"sharpe": 1.5, "turnover": 0.82, "fitness": 1.2},
    )
    decision = EvaluationDecision(
        candidate_id="cand-1",
        policy_version="v1",
        passed=False,
        rejection_reasons=["THRESHOLD_FAILED:turnover"],
    )
    cand = AlphaCandidate(
        candidate_id="cand-1",
        expression="subtract(close, open)",
        fingerprint="fp1",
    )
    exp = CandidateExperiment(
        candidate=cand,
        simulation=sim,
        evaluation=decision,
        rejection_reasons=["THRESHOLD_FAILED:turnover"],
    )

    feedback = _build_prior_feedback([exp])
    assert "Prior signal" in feedback
    assert "Turnover" in feedback
    assert "0.82" in feedback
