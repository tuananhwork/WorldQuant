"""Unit tests for metric-driven candidate mutation engine."""

from __future__ import annotations

from brain_research.agents.evaluation_agent import EvaluationAgent
from brain_research.application.generation import _build_prior_feedback
from brain_research.domain.evaluation import EvaluationPolicy
from brain_research.domain.models import (
    AlphaCandidate,
    CandidateExperiment,
    EvaluationDecision,
    ExecutionMode,
    ExternalOperationStatus,
    SimulationResult,
)


class DummyGenerator:
    """Mock generator for AlphaAgent tests."""

    def generate(self, packet, **kwargs):
        raise NotImplementedError()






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
