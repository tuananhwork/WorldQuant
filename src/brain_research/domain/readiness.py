"""Explicit candidate readiness decisions.

Heuristic performance signals can prioritize exploration, but can never certify
promotion or submission. Those tiers require the deterministic policy gates and
recorded evidence supplied by evaluation, robustness, and portfolio checks.
"""

from __future__ import annotations

from enum import StrEnum

from pydantic import Field

from brain_research.domain.models import AlphaCandidate
from brain_research.domain.models_core import PolicySnapshot, StrictModel
from brain_research.domain.models_execution import EvaluationDecision, SimulationResult
from brain_research.domain.policy_thresholds import resolve_policy_thresholds
from brain_research.domain.portfolio_fit import PortfolioAssessment
from brain_research.domain.promotion import PromotionDecision
from brain_research.domain.robustness_analysis import RobustnessReport


class CandidateReadiness(StrEnum):
    EXPLORATION_ONLY = "EXPLORATION_ONLY"
    QUALIFIED_FOR_PROMOTION = "QUALIFIED_FOR_PROMOTION"
    ELIGIBLE_FOR_SUBMIT = "ELIGIBLE_FOR_SUBMIT"


class CandidateReadinessDecision(StrictModel):
    """Typed, auditable tier; the flags are deliberately not interchangeable."""

    candidate_id: str = Field(min_length=1, max_length=128)
    readiness: CandidateReadiness = CandidateReadiness.EXPLORATION_ONLY
    promising_for_exploration: bool = False
    qualified_for_promotion: bool = False
    eligible_for_submit: bool = False
    reasons: list[str] = Field(default_factory=list)


# Permissive exploration band, expressed as fractions of the active policy limits.
_EXPLORATION_SHARPE_RATIO = 0.80
_EXPLORATION_FITNESS_RATIO = 0.70


class CandidateReadinessService:
    """Separate exploratory ranking from policy/evidence certification."""

    @staticmethod
    def promising_for_exploration(simulation: SimulationResult | None) -> bool:
        """A permissive signal used only to spend more research budget."""
        if simulation is None:
            return False
        metrics = simulation.metrics
        sharpe = float(metrics.get("sharpe", 0.0) or 0.0)
        fitness = float(metrics.get("fitness", 0.0) or 0.0)
        turnover = float(metrics.get("turnover", 0.0) or 0.0)
        limits = resolve_policy_thresholds()
        return (
            sharpe >= limits.min_sharpe
            and fitness < limits.min_fitness
            and turnover <= limits.max_turnover
        ) or (
            sharpe >= _EXPLORATION_SHARPE_RATIO * limits.min_sharpe
            and fitness >= _EXPLORATION_FITNESS_RATIO * limits.min_fitness
        )

    @classmethod
    def assess(
        cls,
        *,
        candidate: AlphaCandidate,
        simulation: SimulationResult | None = None,
        evaluation: EvaluationDecision | None = None,
        promotion: PromotionDecision | None = None,
        robustness: RobustnessReport | None = None,
        portfolio: PortfolioAssessment | None = None,
        policy: PolicySnapshot | None = None,
    ) -> CandidateReadinessDecision:
        promising = cls.promising_for_exploration(simulation)
        reasons: list[str] = []
        qualified = bool(promotion and promotion.promoted)
        if not qualified:
            reasons.extend(
                promotion.rejection_reasons
                if promotion
                else ["PROMOTION_NOT_CERTIFIED"]
            )
        eligible = qualified
        if policy is not None:
            if not policy.autonomous_submit_enabled:
                reasons.append("POLICY_DISABLED")
                eligible = False
            if not policy.submit_contract_verified:
                reasons.append("SUBMIT_CONTRACT_UNVERIFIED")
                eligible = False
        if evaluation is None or not evaluation.passed:
            eligible = False
            if "EVALUATION_FAILED" not in reasons:
                reasons.append("EVALUATION_FAILED")
        if simulation is None or not simulation.evidence_refs:
            eligible = False
            reasons.append("MISSING_SIMULATION_EVIDENCE")
        if robustness is None or not getattr(robustness, "passed", False):
            eligible = False
            reasons.append("ROBUSTNESS_NOT_CERTIFIED")
        if portfolio is None:
            eligible = False
            reasons.append("DECORRELATION_NOT_CERTIFIED")
        elif (
            portfolio.max_absolute_correlation is not None
            and portfolio.max_absolute_correlation > 0.50
        ):
            eligible = False
            reasons.append("DECORRELATION_POLICY_FAILED")
        readiness = (
            CandidateReadiness.ELIGIBLE_FOR_SUBMIT
            if eligible
            else CandidateReadiness.QUALIFIED_FOR_PROMOTION
            if qualified
            else CandidateReadiness.EXPLORATION_ONLY
        )
        return CandidateReadinessDecision(
            candidate_id=candidate.candidate_id,
            readiness=readiness,
            promising_for_exploration=promising,
            qualified_for_promotion=qualified,
            eligible_for_submit=eligible,
            reasons=list(dict.fromkeys(reasons)),
        )
