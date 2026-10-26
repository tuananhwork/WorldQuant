"""Regression tests separating exploration heuristics from certification gates."""

from brain_research.domain.alpha import ExpressionCompiler, default_catalog
from brain_research.domain.models_core import (
    ExecutionMode,
    ExternalOperationStatus,
    PolicySnapshot,
)
from brain_research.domain.models_execution import EvaluationDecision, SimulationResult
from brain_research.domain.portfolio_correlation import CapabilityStatus
from brain_research.domain.portfolio_fit import PortfolioAssessment
from brain_research.domain.promotion import PromotionDecision, PromotionStage
from brain_research.domain.readiness import (
    CandidateReadiness,
    CandidateReadinessService,
)
from brain_research.domain.robustness_analysis import RobustnessReport, RobustnessStatus


def _candidate():
    return ExpressionCompiler(default_catalog()).compile(
        candidate_id="cand-readiness", expression="rank(close)"
    )


def _simulation():
    return SimulationResult(
        operation_key="sim-readiness",
        candidate_id="cand-readiness",
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.REAL,
        metrics={"sharpe": 2.0, "fitness": 1.0, "turnover": 0.2},
        evidence_refs=["sim-artifact"],
    )


def test_high_sharpe_does_not_bypass_failed_evidence_robustness_or_correlation():
    result = CandidateReadinessService.assess(
        candidate=_candidate(),
        simulation=_simulation(),
        evaluation=EvaluationDecision(
            candidate_id="cand-readiness", policy_version="p", passed=True
        ),
        promotion=PromotionDecision(
            candidate_id="cand-readiness",
            expression="rank(close)",
            stage=PromotionStage.REJECTED,
            rejection_reasons=["ROBUSTNESS_FAILED"],
        ),
        robustness=RobustnessReport(
            candidate_id="cand-readiness",
            passed=False,
            status=RobustnessStatus.FRAGILE,
        ),
        portfolio=PortfolioAssessment(
            candidate_id="cand-readiness",
            expression="rank(close)",
            is_structurally_novel=False,
            structural_novelty_score=0.0,
            max_correlation=0.9,
            max_absolute_correlation=0.9,
            correlation_status=CapabilityStatus.LOCAL_APPROXIMATION,
            marginal_sharpe_gain=0.0,
        ),
        policy=PolicySnapshot(
            version="p", autonomous_submit_enabled=True, submit_contract_verified=True
        ),
    )
    assert result.promising_for_exploration is True
    assert result.qualified_for_promotion is False
    assert result.eligible_for_submit is False
    assert result.readiness == CandidateReadiness.EXPLORATION_ONLY


def test_certified_candidate_is_eligible_only_with_policy_and_evidence():
    result = CandidateReadinessService.assess(
        candidate=_candidate(),
        simulation=_simulation(),
        evaluation=EvaluationDecision(
            candidate_id="cand-readiness", policy_version="p", passed=True
        ),
        promotion=PromotionDecision(
            candidate_id="cand-readiness",
            expression="rank(close)",
            stage=PromotionStage.PROMOTED,
            promoted=True,
        ),
        robustness=RobustnessReport(
            candidate_id="cand-readiness",
            passed=True,
            status=RobustnessStatus.ROBUST,
            confidence=0.9,
        ),
        portfolio=PortfolioAssessment(
            candidate_id="cand-readiness",
            expression="rank(close)",
            is_structurally_novel=True,
            structural_novelty_score=0.8,
            max_correlation=0.1,
            max_absolute_correlation=0.1,
            correlation_status=CapabilityStatus.LOCAL_APPROXIMATION,
            marginal_sharpe_gain=0.1,
        ),
        policy=PolicySnapshot(
            version="p", autonomous_submit_enabled=True, submit_contract_verified=True
        ),
    )
    assert result.promising_for_exploration is True
    assert result.qualified_for_promotion is True
    assert result.eligible_for_submit is True
    assert result.readiness == CandidateReadiness.ELIGIBLE_FOR_SUBMIT
