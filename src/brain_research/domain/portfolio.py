"""Portfolio Intelligence domain models, contracts, and capability reporting.

Evaluates structural novelty, cross-alpha correlation, exposure overlap, and
incremental portfolio value without faking live WorldQuant services.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from enum import StrEnum
from typing import Protocol

from pydantic import Field

from brain_research.domain.models import AlphaCandidate, StrictModel, utc_now


class CapabilityStatus(StrEnum):
    """Honest capability availability state."""

    AVAILABLE = "AVAILABLE"
    PARTIAL = "PARTIAL"
    UNAVAILABLE = "UNAVAILABLE"


class PortfolioAssessment(StrictModel):
    """Holistic portfolio evaluation result for an alpha candidate."""

    candidate_id: str = Field(min_length=1, max_length=128)
    expression: str = Field(min_length=1, max_length=16_384)
    structural_novelty_score: float = Field(default=1.0, ge=0.0, le=1.0)
    is_structurally_novel: bool = True
    structural_novelty_status: CapabilityStatus = CapabilityStatus.AVAILABLE
    correlation_status: CapabilityStatus = CapabilityStatus.UNAVAILABLE
    max_correlation: float | None = None
    correlated_alpha_id: str | None = None
    exposure_overlap_status: CapabilityStatus = CapabilityStatus.UNAVAILABLE
    max_exposure_overlap: float | None = None
    incremental_portfolio_value: float = Field(default=0.0, ge=0.0, le=1.0)
    is_portfolio_ready: bool = False
    rejection_reasons: list[str] = Field(default_factory=list)
    assessment_summary: str = ""
    checked_at: datetime = Field(default_factory=utc_now)


class PortfolioNoveltyCheck(StrictModel):
    """Legacy/structural token similarity result."""

    candidate_id: str = Field(min_length=1, max_length=128)
    is_novel: bool = True
    max_correlation: float | None = None
    correlated_alpha_id: str | None = None
    reason: str = "NO_PORTFOLIO_ENGINE_ATTACHED"
    similarity_score: float = 0.0
    checked_at: datetime = Field(default_factory=utc_now)


class PortfolioEvaluator(Protocol):
    """Contract for cross-alpha correlation and portfolio novelty evaluation."""

    def check_novelty(
        self, candidate: AlphaCandidate, existing_expressions: Sequence[str]
    ) -> PortfolioNoveltyCheck:
        """Evaluate whether candidate is novel compared to reference alphas."""
        ...

    def assess_portfolio_fit(
        self,
        candidate: AlphaCandidate,
        existing_expressions: Sequence[str],
        candidate_sharpe: float = 0.0,
    ) -> PortfolioAssessment:
        """Perform multi-dimensional portfolio intelligence assessment."""
        ...


class LocalPortfolioNoveltyHook:
    """Honest local novelty evaluator using expression fingerprint and similarity.

    Reports AVAILABLE for structural novelty and UNAVAILABLE for remote correlation.
    """

    def check_novelty(
        self, candidate: AlphaCandidate, existing_expressions: Sequence[str]
    ) -> PortfolioNoveltyCheck:
        if not existing_expressions:
            return PortfolioNoveltyCheck(
                candidate_id=candidate.candidate_id,
                is_novel=True,
                reason="EMPTY_REFERENCE_PORTFOLIO",
                similarity_score=0.0,
            )

        cand_tokens = set(
            candidate.expression.replace("(", " ")
            .replace(")", " ")
            .replace(",", " ")
            .split()
        )
        max_sim = 0.0
        most_similar: str | None = None

        for idx, other_expr in enumerate(existing_expressions):
            if candidate.expression == other_expr:
                return PortfolioNoveltyCheck(
                    candidate_id=candidate.candidate_id,
                    is_novel=False,
                    max_correlation=1.0,
                    correlated_alpha_id=f"portfolio-alpha-{idx + 1}",
                    reason="EXACT_EXPRESSION_DUPLICATE_IN_PORTFOLIO",
                    similarity_score=1.0,
                )
            other_tokens = set(
                other_expr.replace("(", " ")
                .replace(")", " ")
                .replace(",", " ")
                .split()
            )
            if cand_tokens and other_tokens:
                jaccard = len(cand_tokens & other_tokens) / len(
                    cand_tokens | other_tokens
                )
                if jaccard > max_sim:
                    max_sim = jaccard
                    most_similar = f"portfolio-alpha-{idx + 1}"

        is_novel = max_sim < 0.85
        reason = (
            "PASSED_LOCAL_TOKEN_NOVELTY_CHECK "
            "(note: remote correlation engine not connected)"
            if is_novel
            else f"HIGH_STRUCTURAL_SIMILARITY_WITH_{most_similar}"
        )
        return PortfolioNoveltyCheck(
            candidate_id=candidate.candidate_id,
            is_novel=is_novel,
            correlated_alpha_id=most_similar if not is_novel else None,
            reason=reason,
            similarity_score=max_sim,
        )

    def assess_portfolio_fit(
        self,
        candidate: AlphaCandidate,
        existing_expressions: Sequence[str],
        candidate_sharpe: float = 0.0,
    ) -> PortfolioAssessment:
        novelty = self.check_novelty(candidate, existing_expressions)
        reasons: list[str] = []
        if not novelty.is_novel:
            reasons.append(
                f"STRUCTURAL_SIMILARITY_HIGH:{novelty.similarity_score:.2f}"
            )

        novelty_score = round(max(0.0, 1.0 - novelty.similarity_score), 3)
        norm_sharpe = min(1.0, max(0.0, candidate_sharpe / 2.0))
        incremental_val = round(novelty_score * norm_sharpe, 3)
        is_ready = novelty.is_novel and candidate_sharpe >= 1.25

        summary = (
            f"Local Novelty={novelty_score:.2f} (Status: AVAILABLE). "
            f"Remote Correlation: UNAVAILABLE. "
            f"Incremental Value={incremental_val:.2f}. "
            f"Portfolio Ready={'YES' if is_ready else 'NO'}."
        )

        return PortfolioAssessment(
            candidate_id=candidate.candidate_id,
            expression=candidate.expression,
            structural_novelty_score=novelty_score,
            is_structurally_novel=novelty.is_novel,
            structural_novelty_status=CapabilityStatus.AVAILABLE,
            correlation_status=CapabilityStatus.UNAVAILABLE,
            max_correlation=novelty.max_correlation,
            correlated_alpha_id=novelty.correlated_alpha_id,
            exposure_overlap_status=CapabilityStatus.UNAVAILABLE,
            incremental_portfolio_value=incremental_val,
            is_portfolio_ready=is_ready,
            rejection_reasons=reasons,
            assessment_summary=summary,
        )
