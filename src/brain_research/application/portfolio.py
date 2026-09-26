"""Portfolio Intelligence application service.

Coordinates structural AST/token novelty checking, external correlation query
interfaces, and incremental portfolio value scoring.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

import numpy as np

from brain_research.domain.models import (
    AlphaCandidate,
    ASTPrefilterResult,
    CorrelationCheckResult,
    DecorrelationCheckResult,
    SignalReturnVector,
)
from brain_research.domain.portfolio import (
    CapabilityStatus,
    LocalPortfolioNoveltyHook,
    PortfolioAssessment,
    PortfolioEvaluator,
    PortfolioManager,
    PortfolioNoveltyCheck,
    SignalCorrelationMemory,
    check_signal_correlation,
    compute_ast_similarity,
    compute_pnl_correlation,
)

__all__ = [
    "ASTPrefilterResult",
    "CorrelationCheckResult",
    "DecorrelationCheckResult",
    "PortfolioIntelligence",
    "PortfolioManager",
    "SignalCorrelationMemory",
    "SignalReturnVector",
    "check_signal_correlation",
    "compute_ast_similarity",
    "compute_pnl_correlation",
]


class PortfolioIntelligence:
    """Evaluates alpha candidates against the active alpha portfolio.

    Provides honest capability status: local structural novelty is AVAILABLE,
    while live WorldQuant correlation is reported as UNAVAILABLE when the remote
    engine is not connected.
    """

    def __init__(
        self,
        evaluator: PortfolioEvaluator | None = None,
        portfolio_manager: PortfolioManager | None = None,
    ) -> None:
        self.evaluator = evaluator or LocalPortfolioNoveltyHook()
        self.portfolio_manager = portfolio_manager or PortfolioManager()

    def hydrate_from_submission_store(self, submission_store: Any) -> int:
        """Hydrate known submitted portfolio expressions from a submission store into the portfolio manager."""
        if submission_store is None:
            return 0
        try:
            records = (
                submission_store.list_submitted()
                if hasattr(submission_store, "list_submitted")
                else (
                    submission_store.get_submitted_alphas()
                    if hasattr(submission_store, "get_submitted_alphas")
                    else []
                )
            )
            exprs_map = {
                (
                    r.alpha_id or r.external_id or r.candidate_id or f"alpha_{i}"
                ): r.expression
                for i, r in enumerate(records)
                if getattr(r, "expression", None)
            }
            return self.portfolio_manager.hydrate_known_expressions(exprs_map)
        except Exception:
            return 0

    def prefilter_candidate_offline(
        self,
        candidate_expr: str,
        max_ast_similarity: float | None = None,
        candidate_id: str = "candidate",
    ) -> ASTPrefilterResult:
        """Offline Fast Pass: check AST similarity against all known submitted portfolio alphas."""
        return self.portfolio_manager.prefilter_candidate_offline(
            candidate_expr=candidate_expr,
            max_ast_similarity=max_ast_similarity,
            candidate_id=candidate_id,
        )

    def check_novelty(
        self, candidate: AlphaCandidate, existing_portfolio: Sequence[str]
    ) -> PortfolioNoveltyCheck:
        """Perform token/structural novelty comparison."""
        return self.evaluator.check_novelty(candidate, existing_portfolio)

    def is_decorrelated(
        self,
        candidate: AlphaCandidate | str,
        portfolio: Sequence[AlphaCandidate | str]
        | dict[str, Sequence[float]]
        | Sequence[dict[str, Any]],
        candidate_returns: Sequence[float] | None = None,
        existing_returns_map: dict[str, Sequence[float]] | None = None,
        max_ast_similarity: float | None = None,
        max_correlation_threshold: float | None = None,
    ) -> bool:
        """Check if candidate is decorrelated using 2-stage Fast Pass & Detailed Pass."""
        return self.portfolio_manager.is_decorrelated(
            candidate=candidate,
            portfolio=portfolio,
            candidate_returns=candidate_returns,
            existing_returns_map=existing_returns_map,
            max_ast_similarity=max_ast_similarity,
            max_correlation_threshold=max_correlation_threshold,
        )

    def check_decorrelation(
        self,
        candidate: AlphaCandidate | str,
        portfolio: Sequence[AlphaCandidate | str]
        | dict[str, Sequence[float]]
        | Sequence[dict[str, Any]],
        candidate_returns: Sequence[float] | None = None,
        existing_returns_map: dict[str, Sequence[float]] | None = None,
        max_ast_similarity: float | None = None,
        max_correlation_threshold: float | None = None,
    ) -> DecorrelationCheckResult:
        """Detailed 2-stage decorrelation assessment."""
        return self.portfolio_manager.check_decorrelation(
            candidate=candidate,
            portfolio=portfolio,
            candidate_returns=candidate_returns,
            existing_returns_map=existing_returns_map,
            max_ast_similarity=max_ast_similarity,
            max_correlation_threshold=max_correlation_threshold,
        )

    def evaluate_candidate_decorrelation(
        self,
        candidate: AlphaCandidate | str,
        portfolio: Sequence[AlphaCandidate | str]
        | dict[str, Sequence[float]]
        | Sequence[dict[str, Any]]
        | SignalCorrelationMemory
        | None = None,
        candidate_returns: Sequence[float] | None = None,
        existing_returns_map: dict[str, Sequence[float]] | None = None,
        max_ast_similarity: float | None = None,
        max_correlation_threshold: float | None = None,
        signal_memory: SignalCorrelationMemory | None = None,
    ) -> DecorrelationCheckResult:
        """Offline pre-flight decorrelation evaluation using AST & Spearman/Pearson Signal Correlation."""
        return self.portfolio_manager.evaluate_candidate_decorrelation(
            candidate=candidate,
            portfolio=portfolio,
            candidate_returns=candidate_returns,
            existing_returns_map=existing_returns_map,
            max_ast_similarity=max_ast_similarity,
            max_correlation_threshold=max_correlation_threshold,
            signal_memory=signal_memory,
        )

    def check_signal_correlation(
        self,
        candidate_returns: Sequence[float],
        memory: SignalCorrelationMemory | None = None,
        threshold: float | None = None,
        method: str = "spearman",
        candidate_id: str = "candidate",
    ) -> CorrelationCheckResult:
        """Check candidate return vector against SignalCorrelationMemory."""
        return self.portfolio_manager.check_signal_correlation(
            candidate_returns=candidate_returns,
            memory=memory,
            threshold=threshold,
            method=method,
            candidate_id=candidate_id,
        )

    def cache_returns(
        self, key_or_id: str, returns: Sequence[float]
    ) -> np.ndarray[Any, Any]:
        """Cache vector returns for an approved Alpha."""
        return self.portfolio_manager.cache_returns(key_or_id, returns)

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

    def select_portfolio_subset(
        self,
        discovered_pool: Sequence[dict[str, Any]],
        existing_portfolio: Sequence[str] | None = None,
    ) -> list[dict[str, Any]]:
        """Phase 6 Decoupled Portfolio Selection Mode.

        Takes a pool of DISCOVERED single alphas, performs correlation/novelty analysis,
        and selects an optimal orthogonal subset for portfolio allocation.

        CRITICAL GUARANTEE: Does NOT retroactively mark non-selected discovered alphas as REJECTED.
        All candidates in pool transition to PORTFOLIO_ANALYZED, while selected subset
        transitions to PORTFOLIO_SELECTED.
        """
        from brain_research.domain.models import CandidateStatus

        selected_portfolio: list[dict[str, Any]] = []
        active_portfolio_exprs: list[str] = list(existing_portfolio or [])

        for item in discovered_pool:
            cand = item.get("cand")
            expr = item.get("expression") or (cand.expression if cand else "")
            cand_obj = (
                cand
                if isinstance(cand, AlphaCandidate)
                else AlphaCandidate(
                    candidate_id=item.get("candidate_id", "cand-p6"),
                    hypothesis_id="hyp-p6",
                    expression=expr,
                    fingerprint=f"fp-{expr}",
                )
            )

            # Analyze portfolio fit against active portfolio expressions
            assessment = self.assess_candidate(
                candidate=cand_obj,
                existing_portfolio=active_portfolio_exprs,
                candidate_sharpe=item.get("sharpe", 0.0),
            )

            # Mark item as PORTFOLIO_ANALYZED
            item["portfolio_assessment"] = assessment
            if hasattr(cand_obj, "status"):
                cand_obj.status = CandidateStatus.PORTFOLIO_ANALYZED
            item["status"] = CandidateStatus.PORTFOLIO_ANALYZED

            # Check if candidate meets portfolio selection criteria (orthogonal/novel & viable)
            if assessment.is_portfolio_ready or assessment.is_structurally_novel:
                if hasattr(cand_obj, "status"):
                    cand_obj.status = CandidateStatus.PORTFOLIO_SELECTED
                item["status"] = CandidateStatus.PORTFOLIO_SELECTED
                selected_portfolio.append(item)
                active_portfolio_exprs.append(expr)

        return selected_portfolio
