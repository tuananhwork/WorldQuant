"""Strategic refinement cannot borrow another hypothesis's operational context."""

from unittest.mock import MagicMock

from brain_research.application.decision_service import StrategicDecisionService
from brain_research.domain.models import AlphaCandidate, CandidateExperiment
from brain_research.domain.models_execution import EvaluationDecision, SimulationResult
from brain_research.domain.models_research import ResearchHypothesis
from brain_research.graph.state import GraphStateModel
from brain_research.llm_contracts.strategist import SynthesisReflectionDecision


def test_cross_hypothesis_target_is_rejected_before_refinement() -> None:
    active = AlphaCandidate(
        candidate_id="active",
        expression="rank(volume)",
        hypothesis_id="liquidity",
        fingerprint="active",
    )
    foreign = AlphaCandidate(
        candidate_id="foreign",
        expression="rank(close)",
        hypothesis_id="momentum",
        fingerprint="foreign",
    )
    agent = MagicMock()
    agent.reflect_and_decide_strategy.return_value = SynthesisReflectionDecision(
        chosen_decision="DEEP_REFINE",
        target_candidate_id="foreign",
        economic_diagnosis="Prior candidate has higher Sharpe",
    )
    outcome = StrategicDecisionService(alpha_agent=agent).decide(
        GraphStateModel(
            run_id="scope",
            candidate=active,
            candidate_batch=[active],
            current_hypothesis=ResearchHypothesis(
                hypothesis_id="liquidity", statement="Liquidity"
            ),
            experiments=[
                CandidateExperiment(candidate=foreign, metrics={"sharpe": 1.5})
            ],
        )
    )
    agent.refine_with_strategic_directive.assert_not_called()
    assert outcome["status"] == "BLOCKED"
    assert outcome["research_decision_reason"] == "TARGET_HYPOTHESIS_MISMATCH"


def test_failed_candidate_pivot_is_not_relabelled_as_strategist_promotion() -> None:
    candidate = AlphaCandidate(
        candidate_id="promising",
        expression="rank(close)",
        hypothesis_id="price",
        fingerprint="promising",
    )
    agent = MagicMock()
    agent.reflect_and_decide_strategy.return_value = SynthesisReflectionDecision(
        chosen_decision="ORTHOGONAL_PIVOT",
        target_candidate_id="promising",
        economic_diagnosis="Needs an independent interaction",
    )
    agent.refine_with_strategic_directive.return_value = []
    outcome = StrategicDecisionService(alpha_agent=agent).decide(
        GraphStateModel(
            run_id="pivot",
            candidate=candidate,
            candidate_batch=[candidate],
            current_hypothesis=ResearchHypothesis(
                hypothesis_id="price", statement="Price"
            ),
            simulation=SimulationResult(
                operation_key="pivot",
                candidate_id="promising",
                status="SUCCEEDED",
                execution_mode="REAL",
                metrics={"sharpe": 0.70, "fitness": 0.40, "pnl": 700000},
            ),
            evaluation=EvaluationDecision(
                candidate_id="promising",
                policy_version="test",
                passed=False,
                rejection_reasons=["LOW_FITNESS"],
            ),
        )
    )
    assert outcome["research_decision_reason"] != "STRATEGIST_CHOSE_PROMOTE"
    agent.refine_with_strategic_directive.assert_called_once()


def test_same_hypothesis_rollback_uses_target_evidence_not_current_scorecard() -> None:
    target = AlphaCandidate(
        candidate_id="peak",
        expression="rank(close)",
        hypothesis_id="price",
        fingerprint="peak",
    )
    active = AlphaCandidate(
        candidate_id="latest",
        expression="rank(volume)",
        hypothesis_id="price",
        fingerprint="latest",
    )
    target_simulation = SimulationResult(
        operation_key="peak",
        candidate_id="peak",
        status="SUCCEEDED",
        execution_mode="REAL",
        metrics={"sharpe": 1.3, "fitness": 0.9},
    )
    target_evaluation = EvaluationDecision(
        candidate_id="peak",
        policy_version="test",
        passed=False,
        rejection_reasons=["LOW_FITNESS"],
    )
    agent = MagicMock()
    agent.reflect_and_decide_strategy.return_value = SynthesisReflectionDecision(
        chosen_decision="DEEP_REFINE",
        target_candidate_id="peak",
        economic_diagnosis="Refine the same-hypothesis peak",
    )
    agent.refine_with_strategic_directive.return_value = []
    StrategicDecisionService(alpha_agent=agent).decide(
        GraphStateModel(
            run_id="bound-scorecard",
            candidate=active,
            candidate_batch=[active],
            current_hypothesis=ResearchHypothesis(
                hypothesis_id="price", statement="Price"
            ),
            simulation=SimulationResult(
                operation_key="latest",
                candidate_id="latest",
                status="SUCCEEDED",
                execution_mode="REAL",
                metrics={"sharpe": 0.02},
            ),
            evaluation=EvaluationDecision(
                candidate_id="latest",
                policy_version="test",
                passed=False,
                rejection_reasons=["LOW_SHARPE"],
            ),
            experiments=[
                CandidateExperiment(
                    candidate=target,
                    simulation=target_simulation,
                    evaluation=target_evaluation,
                    metrics=target_simulation.metrics,
                )
            ],
        )
    )
    kwargs = agent.refine_with_strategic_directive.call_args.kwargs
    assert kwargs["simulation"] == target_simulation
    assert kwargs["evaluation"] == target_evaluation
    assert kwargs["rejection_reasons"] == ["LOW_FITNESS"]
