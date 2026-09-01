"""Unit tests for metric-driven candidate mutation engine."""

from __future__ import annotations

from brain_research.agents.alpha_agent import AlphaAgent, apply_metric_remediation
from brain_research.agents.evaluation_agent import EvaluationAgent
from brain_research.application.generation import _build_prior_feedback
from brain_research.domain.alpha import ExpressionCompiler, default_catalog
from brain_research.domain.evaluation import EvaluationPolicy
from brain_research.domain.models import (
    AlphaCandidate,
    CandidateExperiment,
    CandidateStatus,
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


def test_high_turnover_mutation() -> None:
    """Test Case 1: Mutation of HIGH_TURNOVER expression produces ts_decay_linear or ts_mean or ts_delay."""
    expr = "subtract(close, open)"
    reasons = ["HIGH_TURNOVER"]

    # 1. Direct apply_metric_remediation
    remediated = apply_metric_remediation(expr, reasons)
    assert len(remediated) > 0
    assert any("ts_decay_linear" in r or "ts_mean" in r or "ts_delay" in r for r in remediated)

    # 2. Via AlphaAgent.mutate_expression
    catalog = default_catalog()
    agent = AlphaAgent(generator=DummyGenerator(), catalog=catalog)
    mutated_exprs = agent.mutate_expression(expr, rejection_reasons=reasons)
    assert len(mutated_exprs) > 0
    assert any("ts_decay_linear" in r or "ts_mean" in r for r in mutated_exprs)


def test_concentrated_weight_mutation() -> None:
    """Test Case 2: Mutation of CONCENTRATED_WEIGHT expression produces group_neutralize or group_rank."""
    expr = "subtract(close, open)"
    reasons = ["CONCENTRATED_WEIGHT"]

    # 1. Direct apply_metric_remediation
    remediated = apply_metric_remediation(expr, reasons)
    assert len(remediated) > 0
    assert any("group_neutralize" in r or "group_rank" in r for r in remediated)

    # 2. Via TransformationLibrary
    library = TransformationLibrary()
    lib_remediated = library.apply_metric_remediation(expr, reasons)
    assert len(lib_remediated) > 0
    assert any("group_neutralize" in r or "group_rank" in r for r in lib_remediated)


def test_low_sharpe_mutation() -> None:
    """Mutation of LOW_SHARPE expression produces combinations with medium term signals."""
    expr = "subtract(close, open)"
    reasons = ["LOW_SHARPE"]

    remediated = apply_metric_remediation(expr, reasons)
    assert len(remediated) > 0
    assert any("ts_rank(close,20)" in r or "ts_zscore(returns,10)" in r for r in remediated)


def test_ast_fingerprint_uniqueness_and_validity() -> None:
    """Test Case 3: Mutated candidate AST Fingerprints are unique and statically valid."""
    catalog = default_catalog()
    compiler = ExpressionCompiler(catalog)
    agent = AlphaAgent(generator=DummyGenerator(), catalog=catalog)

    base_candidate = compiler.compile(
        candidate_id="cand-base-001",
        expression="subtract(close, open)",
    )
    assert base_candidate.status == CandidateStatus.STATIC_VALID

    mutations = agent.mutate(
        base_candidate,
        rejection_reasons=["HIGH_TURNOVER", "CONCENTRATED_WEIGHT"],
        limit=3,
    )

    assert len(mutations) > 0
    seen_fingerprints = {base_candidate.fingerprint}

    for mut in mutations:
        # Check static validity
        val = compiler.validate(mut.expression)
        assert val.valid, f"Mutated expression '{mut.expression}' failed static validation: {val.errors}"

        # Check uniqueness
        assert mut.fingerprint not in seen_fingerprints, f"Duplicate fingerprint detected for candidate {mut.candidate_id}"
        seen_fingerprints.add(mut.fingerprint)

        # Check candidate status
        assert mut.status == CandidateStatus.STATIC_VALID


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
    assert "subtract(close, open)" in feedback
    assert "Turnover=0.82" in feedback
    assert "ts_decay_linear" in feedback or "ts_mean" in feedback
