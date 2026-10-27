"""Tests for StrategicDecisionService deep application service (ADR-211)."""

from __future__ import annotations

from unittest.mock import MagicMock

from brain_research.domain.models import (
    AlphaCandidate,
    CandidateEvaluation,
    CandidateSimulation,
    ExperimentDecision,
)
from brain_research.domain.models_core import CandidateStatus
from brain_research.domain.models_research import ResearchHypothesis
from brain_research.domain.run_state import GraphStateModel
from brain_research.graph.decision.service import StrategicDecisionService
from brain_research.llm_contracts.strategist import (
    StrategicDecisionType,
    SynthesisReflectionDecision,
)


def test_strategic_decision_service_initialization():
    service = StrategicDecisionService()
    assert service is not None


def test_strategic_decision_service_promotes_passing_candidate():
    mock_agent = MagicMock()
    mock_agent.reflect_and_decide_strategy.return_value = SynthesisReflectionDecision(
        economic_diagnosis="Candidate passes all policy thresholds with elite Sharpe.",
        chosen_decision=StrategicDecisionType.PROMOTE,
        target_candidate_id="cand-001",
        confidence_score=0.95,
        strategic_directives=[],
    )

    service = StrategicDecisionService(alpha_agent=mock_agent)

    cand = AlphaCandidate(
        candidate_id="cand-001",
        expression="rank(close)",
        hypothesis_id="hyp-001",
        status=CandidateStatus.EVALUATED,
        fingerprint="fp-001",
    )
    sim = CandidateSimulation(
        operation_key="op-1",
        candidate_id="cand-001",
        status="SUCCEEDED",
        execution_mode="REAL",
        metrics={"sharpe": 1.5, "fitness": 1.2, "pnl": 600000.0, "turnover": 0.15},
    )
    evaluation = CandidateEvaluation(
        candidate_id="cand-001",
        policy_version="test-v1",
        passed=True,
    )
    hyp = ResearchHypothesis(
        hypothesis_id="hyp-001",
        statement="Test hypothesis",
        rationale="Economic rationale",
        expected_direction="positive",
    )

    state = GraphStateModel(
        run_id="run-001",
        candidate=cand,
        candidate_id="cand-001",
        candidate_batch=[cand],
        simulation=sim,
        evaluation=evaluation,
        current_hypothesis=hyp,
        hypotheses=[hyp],
    )

    outcome = service.decide(state)
    assert outcome["research_decision"] == ExperimentDecision.PROMOTE.value
    assert outcome["candidate_id"] == "cand-001"
