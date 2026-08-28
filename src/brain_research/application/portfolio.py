"""Portfolio Intelligence application service.

Coordinates structural AST/token novelty checking, external correlation query
interfaces, and incremental portfolio value scoring.
"""

from __future__ import annotations

from collections.abc import Sequence

from brain_research.domain.models import AlphaCandidate
from brain_research.domain.portfolio import (
    CapabilityStatus,
    LocalPortfolioNoveltyHook,
    PortfolioAssessment,
    PortfolioEvaluator,
    PortfolioNoveltyCheck,
)


class PortfolioIntelligence:
    """Evaluates alpha candidates against the active alpha portfolio.

    Provides honest capability status: local structural novelty is AVAILABLE,
    while live WorldQuant correlation is reported as UNAVAILABLE when the remote
    engine is not connected.
    """

    def __init__(self, evaluator: PortfolioEvaluator | None = None) -> None:
        self.evaluator = evaluator or LocalPortfolioNoveltyHook()

    def check_novelty(
        self, candidate: AlphaCandidate, existing_portfolio: Sequence[str]
    ) -> PortfolioNoveltyCheck:
        """Perform token/structural novelty comparison."""
        return self.evaluator.check_novelty(candidate, existing_portfolio)

    def assess_candidate(
        self,
        candidate: AlphaCandidate,
        existing_portfolio: Sequence[str],
        candidate_sharpe: float = 0.0,
        candidate_returns: Sequence[float] | None = None,
        existing_returns_map: dict[str, Sequence[float]] | None = None,
    ) -> PortfolioAssessment:
        """Perform portfolio assessment with explicit capability statuses."""
        if hasattr(self.evaluator, "assess_portfolio_fit"):
            return self.evaluator.assess_portfolio_fit(
                candidate,
                existing_portfolio,
                candidate_sharpe=candidate_sharpe,
                candidate_returns=candidate_returns,
                existing_returns_map=existing_returns_map,
            )

        novelty = self.check_novelty(candidate, existing_portfolio)
        return PortfolioAssessment(
            candidate_id=candidate.candidate_id,
            expression=candidate.expression,
            structural_novelty_score=1.0 - novelty.similarity_score,
            is_structurally_novel=novelty.is_novel,
            structural_novelty_status=CapabilityStatus.AVAILABLE,
            correlation_status=CapabilityStatus.UNAVAILABLE,
            max_correlation=novelty.max_correlation,
            correlated_alpha_id=novelty.correlated_alpha_id,
            exposure_overlap_status=CapabilityStatus.UNAVAILABLE,
            incremental_portfolio_value=0.5 if novelty.is_novel else 0.0,
            is_portfolio_ready=novelty.is_novel and candidate_sharpe >= 1.25,
            rejection_reasons=[] if novelty.is_novel else [novelty.reason],
            assessment_summary=novelty.reason,
        )
