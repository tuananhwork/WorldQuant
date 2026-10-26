"""Alpha Promotion application service.

Coordinates the multi-stage evaluation pipeline to ensure that candidate alphas
meet all quality, robustness, and portfolio criteria before promotion.
"""

from __future__ import annotations

from brain_research.config import Settings
from brain_research.domain.models import AlphaCandidate, Experiment
from brain_research.domain.models_execution import EvaluationDecision
from brain_research.domain.models_research import ResearchPacket
from brain_research.domain.portfolio_fit import PortfolioAssessment
from brain_research.domain.promotion import (
    AlphaPromotionPolicy,
    PromotionDecision,
)
from brain_research.domain.robustness_analysis import RobustnessReport


class PromotionService:
    """Service evaluating alpha candidates through sequential promotion gates."""

    def __init__(
        self,
        policy: AlphaPromotionPolicy | None = None,
        settings: Settings | None = None,
    ) -> None:
        if policy is not None:
            self.policy = policy
        elif settings is not None:
            self.policy = AlphaPromotionPolicy.from_settings(settings)
        else:
            self.policy = AlphaPromotionPolicy()

    def certify_candidate(
        self,
        *,
        candidate: AlphaCandidate,
        evaluation: EvaluationDecision | None,
        robustness: RobustnessReport | None = None,
        portfolio: PortfolioAssessment | None = None,
        experiments: list[Experiment] | None = None,
        research_packet: ResearchPacket | None = None,
    ) -> PromotionDecision:
        """Execute deterministic multi-stage promotion certification."""
        return self.policy.evaluate_promotion(
            candidate=candidate,
            evaluation=evaluation,
            robustness=robustness,
            portfolio=portfolio,
            experiments=experiments,
            research_packet=research_packet,
        )
