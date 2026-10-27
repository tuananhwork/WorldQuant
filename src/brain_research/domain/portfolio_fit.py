"""Portfolio fit: PortfolioPolicyOutcome, AlphaReturnSeries, MarginalPortfolioContribution, PortfolioDiversificationAssessment and related definitions."""

from __future__ import annotations

import math
from collections.abc import Sequence
from datetime import datetime
from enum import StrEnum
from typing import Any

from pydantic import Field

from brain_research.domain.models import AlphaCandidate
from brain_research.domain.models_core import StrictModel, utc_now
from brain_research.domain.policy_thresholds import resolve_policy_thresholds
from brain_research.domain.portfolio_correlation import (
    CapabilityStatus,
    CorrelationProvider,
    LocalCorrelationEngine,
    PortfolioCorrelationMatrix,
    RemoteCorrelationEngineAdapter,
)
from brain_research.domain.portfolio_vectors import (
    ASTDistanceCalculator,
    FactorVectorExtractor,
    PortfolioMatrixEngine,
)


class PortfolioPolicyOutcome(StrEnum):
    """Explicit decision classifications for portfolio intelligence policy."""

    BOTH_STRONG_AND_DIVERSIFYING = "BOTH_STRONG_AND_DIVERSIFYING"
    INDIVIDUALLY_STRONG_BUT_REDUNDANT = "INDIVIDUALLY_STRONG_BUT_REDUNDANT"
    INDIVIDUALLY_MODERATE_BUT_HIGHLY_DIVERSIFYING = (
        "INDIVIDUALLY_MODERATE_BUT_HIGHLY_DIVERSIFYING"
    )
    INSUFFICIENT_DATA = "INSUFFICIENT_DATA"
    REJECTED_WEAK = "REJECTED_WEAK"


class AlphaReturnSeries(StrictModel):
    """Signal or return time-series representation for an alpha candidate."""

    alpha_id: str = Field(min_length=1, max_length=128)
    expression: str | None = Field(default=None, max_length=16_384)
    returns: list[float] = Field(default_factory=list)
    timestamps: list[datetime | str] | None = None
    frequency: str = "daily"
    source: CapabilityStatus = CapabilityStatus.LOCAL_APPROXIMATION

    @property
    def n_obs(self) -> int:
        return len(self.returns)

    @property
    def valid_returns(self) -> list[float]:
        return [r for r in self.returns if r is not None and not math.isnan(r)]

    @property
    def is_constant(self) -> bool:
        v = self.valid_returns
        if len(v) < 2:
            return True
        first = v[0]
        return all(math.isclose(x, first, abs_tol=1e-12) for x in v)

    @property
    def mean_return(self) -> float:
        v = self.valid_returns
        return sum(v) / len(v) if v else 0.0

    @property
    def std_return(self) -> float:
        v = self.valid_returns
        if len(v) < 2:
            return 0.0
        m = self.mean_return
        var = sum((x - m) ** 2 for x in v) / (len(v) - 1)
        return math.sqrt(max(0.0, var))

    def sharpe_ratio(self, annualization: float = 252.0) -> float:
        std = self.std_return
        if std <= 0.0:
            return 0.0
        return round((self.mean_return / std) * math.sqrt(annualization), 4)


class MarginalPortfolioContribution(StrictModel):
    """Incremental portfolio value analysis for adding a candidate alpha.

    Calculated under an equal-weighted, volatility-normalized portfolio approximation.
    """

    candidate_id: str = Field(min_length=1, max_length=128)
    prior_portfolio_sharpe: float = 0.0
    combined_portfolio_sharpe: float = 0.0
    marginal_sharpe_gain: float = 0.0
    orthogonality_score: float = Field(default=1.0, ge=0.0, le=1.0)
    diversification_ratio: float = Field(default=0.0, ge=0.0, le=1.0)
    hedging_score: float = Field(default=0.0, ge=0.0, le=1.0)
    redundancy_penalty: float = Field(default=0.0, ge=0.0, le=1.0)
    marginal_value_score: float = Field(default=0.0, ge=0.0, le=1.0)
    approximation_type: str = "EQUAL_RISK_VOL_NORMALIZED_APPROXIMATION"
    status: CapabilityStatus = CapabilityStatus.LOCAL_APPROXIMATION


class PortfolioDiversificationAssessment(StrictModel):
    """Factor taxonomy exposure & saturation assessment."""

    primary_category: str | None = None
    sub_category: str | None = None
    archetype: str | None = None
    category_saturation_score: float = Field(default=0.0, ge=0.0, le=1.0)
    is_category_saturated: bool = False
    diversification_recommendation: str = ""
    status: CapabilityStatus = CapabilityStatus.AVAILABLE


class PortfolioNoveltyCheck(StrictModel):
    """Legacy/structural token similarity result."""

    candidate_id: str = Field(min_length=1, max_length=128)
    is_novel: bool = True
    structural_novelty_score: float = 1.0
    max_correlation: float | None = None
    correlated_alpha_id: str | None = None
    reason: str = "NO_PORTFOLIO_ENGINE_ATTACHED"
    similarity_score: float = 0.0
    checked_at: datetime = Field(default_factory=utc_now)


class PortfolioAssessment(StrictModel):
    """Holistic portfolio evaluation result for an alpha candidate."""

    candidate_id: str = Field(min_length=1, max_length=128)
    expression: str = Field(min_length=1, max_length=16_384)
    structural_novelty_score: float = Field(default=1.0, ge=0.0, le=1.0)
    is_structurally_novel: bool = True
    structural_novelty_status: CapabilityStatus = CapabilityStatus.AVAILABLE
    semantic_novelty_score: float = Field(default=1.0, ge=0.0, le=1.0)
    correlation_status: CapabilityStatus = CapabilityStatus.LOCAL_APPROXIMATION
    max_correlation: float | None = None
    max_absolute_correlation: float | None = None
    avg_correlation: float | None = None
    correlated_alpha_id: str | None = None
    marginal_sharpe_gain: float = 0.0
    combined_portfolio_sharpe: float = 0.0
    diversification_ratio: float = 0.0
    redundancy_penalty: float = 0.0
    exposure_overlap_status: CapabilityStatus = CapabilityStatus.UNAVAILABLE
    max_exposure_overlap: float | None = None
    incremental_portfolio_value: float = Field(default=0.0, ge=0.0, le=1.0)
    is_portfolio_ready: bool = False
    policy_outcome: PortfolioPolicyOutcome = (
        PortfolioPolicyOutcome.BOTH_STRONG_AND_DIVERSIFYING
    )
    correlation_matrix: PortfolioCorrelationMatrix | None = None
    marginal_contribution: MarginalPortfolioContribution | None = None
    diversification_assessment: PortfolioDiversificationAssessment | None = None
    rejection_reasons: list[str] = Field(default_factory=list)
    assessment_summary: str = ""
    checked_at: datetime = Field(default_factory=utc_now)


class _PortfolioFitAssessment:
    """Method-object form of `LocalPortfolioNoveltyHook.assess_portfolio_fit`: locals become attributes, phases become methods."""

    def __init__(self, owner: "LocalPortfolioNoveltyHook") -> None:
        self.owner = owner
        self.corr_matrix: PortfolioCorrelationMatrix | None = None

    def run(
        self,
        candidate: AlphaCandidate,
        existing_expressions: Sequence[str],
        candidate_sharpe: float = 0.0,
        candidate_returns: Sequence[float] | None = None,
        existing_returns_map: dict[str, Sequence[float]] | None = None,
        cartography: Any | None = None,
    ) -> PortfolioAssessment:
        self.candidate = candidate
        self.existing_expressions = existing_expressions
        self.candidate_sharpe = candidate_sharpe
        self.candidate_returns = candidate_returns
        self.existing_returns_map = existing_returns_map
        self.cartography = cartography
        self._assess_structural_novelty()

        # Extract Return Series if available
        self._build_correlation_matrix()

        self._summarize_correlation()

        # Factor Diversification Assessment
        self._assess_diversification()

        self._build_marginal_contribution()

        # Evaluate Policy Outcome
        self._check_observation_sufficiency()

        self._resolve_policy_outcome()

        self._check_marginal_gain()

        if self.owner.remote_correlation_connected:
            self.corr_status = CapabilityStatus.REMOTE_AVAILABLE
        elif self.returns_status == CapabilityStatus.AVAILABLE:
            self.corr_status = CapabilityStatus.LOCAL_APPROXIMATION
        else:
            self.corr_status = CapabilityStatus.UNAVAILABLE

        self.source_label = (
            "REAL_SIMULATION_PNL"
            if self.returns_status == CapabilityStatus.AVAILABLE
            else "AST_SIMILARITY_FALLBACK"
        )
        self.summary = (
            f"Novelty={self.nov_check.structural_novelty_score:.2f}, "
            f"MaxAbsCorr={self.max_abs_corr:.2f}, MarginalSharpe={self.marginal_gain:+.2f}, "
            f"DiversificationRatio={self.div_ratio:.2f}, PolicyOutcome={self.policy_outcome.value} ({self.source_label})."
        )

        return PortfolioAssessment(
            candidate_id=self.candidate.candidate_id,
            expression=self.candidate.expression,
            structural_novelty_score=self.nov_check.structural_novelty_score,
            is_structurally_novel=self.nov_check.is_novel,
            structural_novelty_status=CapabilityStatus.AVAILABLE,
            semantic_novelty_score=self.semantic_novelty,
            correlation_status=self.corr_status,
            max_correlation=self.max_corr,
            max_absolute_correlation=self.max_abs_corr,
            avg_correlation=self.avg_corr,
            correlated_alpha_id=self.correlated_id,
            marginal_sharpe_gain=self.marginal_gain,
            combined_portfolio_sharpe=self.comb_sharpe,
            diversification_ratio=self.div_ratio,
            redundancy_penalty=self.redundancy_penalty,
            exposure_overlap_status=CapabilityStatus.UNAVAILABLE,
            incremental_portfolio_value=round(
                max(0.0, min(1.0, (self.marginal_gain + 0.5))), 3
            ),
            is_portfolio_ready=self.is_portfolio_ready,
            policy_outcome=self.policy_outcome,
            correlation_matrix=self.corr_matrix,
            marginal_contribution=self.marginal_contrib,
            diversification_assessment=self.div_assessment,
            rejection_reasons=self.rejection_reasons,
            assessment_summary=self.summary,
        )

    def _assess_structural_novelty(self) -> None:
        """Check structural novelty and semantic similarity against the portfolio."""
        self.nov_check = self.owner.check_novelty(
            self.candidate, self.existing_expressions
        )
        self.rejection_reasons: list[str] = []

        if not self.nov_check.is_novel:
            self.rejection_reasons.append(self.nov_check.reason)

        self.cand_vec = FactorVectorExtractor.extract_vector(self.candidate.expression)
        self.sem_similarities = [
            FactorVectorExtractor.compute_cosine_similarity(
                self.cand_vec, FactorVectorExtractor.extract_vector(e)
            )
            for e in self.existing_expressions
        ]
        self.max_sem_sim = max(self.sem_similarities) if self.sem_similarities else 0.0
        self.semantic_novelty = round(1.0 - self.max_sem_sim, 4)

    def _build_correlation_matrix(self) -> None:
        """Build return series and the correlation matrix against the portfolio."""
        self.cand_series = AlphaReturnSeries(
            alpha_id=self.candidate.candidate_id,
            expression=self.candidate.expression,
            returns=list(self.candidate_returns)
            if self.candidate_returns is not None
            else [],
            source=(
                CapabilityStatus.AVAILABLE
                if self.candidate_returns is not None
                else CapabilityStatus.LOCAL_APPROXIMATION
            ),
        )

        self.port_series_map: dict[str, AlphaReturnSeries] = {}
        self.sim_map: dict[str, float] = {}
        for self.i, self.expr in enumerate(self.existing_expressions):
            self.aid = f"port_alpha_{self.i}"
            self.rets = (
                self.existing_returns_map.get(self.expr, [])
                if self.existing_returns_map
                else []
            )
            self.port_series_map[self.aid] = AlphaReturnSeries(
                alpha_id=self.aid,
                expression=self.expr,
                returns=list(self.rets),
                source=(
                    CapabilityStatus.AVAILABLE
                    if self.rets
                    else CapabilityStatus.LOCAL_APPROXIMATION
                ),
            )
            self.sim_map[self.aid] = ASTDistanceCalculator.compute_similarity(
                self.candidate.expression, self.expr
            )

        # Compute Correlation Matrix using provider if candidate_returns provided
        if (
            self.candidate_returns is not None
            and self.existing_returns_map
            and all(e in self.existing_returns_map for e in self.existing_expressions)
        ):
            self.corr_matrix = self.owner.provider.compute_matrix(
                self.cand_series, self.port_series_map, similarity_map=self.sim_map
            )
        else:
            self.corr_matrix = None

    def _summarize_correlation(self) -> None:
        """Summarize marginal gain, correlation, regime sensitivity and redundancy."""
        (
            self.marginal_gain,
            self.comb_sharpe,
            self.max_abs_corr,
            self.div_ratio,
            self.returns_status,
        ) = PortfolioMatrixEngine.calculate_marginal_contribution(
            candidate_expr=self.candidate.expression,
            candidate_sharpe=self.candidate_sharpe,
            existing_expressions=self.existing_expressions,
            candidate_returns=self.candidate_returns,
            existing_returns_map=self.existing_returns_map,
        )

        self.regime_sensitive = False
        if self.corr_matrix:
            if self.corr_matrix.max_absolute_correlation is not None:
                self.max_abs_corr = self.corr_matrix.max_absolute_correlation
            self.correlated_id = self.corr_matrix.max_correlated_alpha_id
            self.max_corr = self.corr_matrix.max_correlation
            self.avg_corr = self.corr_matrix.avg_correlation
            self.regime_sensitive = any(
                pw.is_regime_sensitive
                for pw in self.corr_matrix.pairwise_correlations.values()
            )
        else:
            self.max_corr = self.max_abs_corr
            self.avg_corr = self.max_corr
            self.correlated_id = self.nov_check.correlated_alpha_id

        if self.regime_sensitive:
            if "UNSTABLE_REGIME_SENSITIVE_CORRELATION" not in self.rejection_reasons:
                self.rejection_reasons.append("UNSTABLE_REGIME_SENSITIVE_CORRELATION")

        # Redundancy penalty takes into account maximum absolute correlation and AST similarity
        self.max_sim = self.nov_check.similarity_score
        self.redundancy_penalty = round(
            max(0.0, min(1.0, self.max_abs_corr * 0.6 + self.max_sim * 0.4)), 4
        )

    def _assess_diversification(self) -> None:
        """Assess the factor category, archetype and saturation."""
        self.primary_category = None
        self.sub_category = None
        self.archetype = None
        self.is_saturated = False
        self.sat_score = 0.0
        self.rec = "Category underexplored; favorable for portfolio entry."

        if self.cartography is not None:
            if hasattr(self.cartography, "get_archetype"):
                self.archetype = self.cartography.get_archetype(
                    self.candidate.expression
                )
            if hasattr(self.cartography, "get_sub_category"):
                self.sub_category = self.cartography.get_sub_category(
                    self.candidate.expression
                )
            if hasattr(self.cartography, "infer_category"):
                self.primary_category = self.cartography.infer_category(
                    self.candidate.expression
                )
            if self.primary_category and hasattr(
                self.cartography, "get_category_saturation_score"
            ):
                self.sat_score = self.cartography.get_category_saturation_score(
                    self.primary_category
                )
                self.is_saturated = self.cartography.is_category_saturated(
                    self.primary_category
                )
                if self.is_saturated:
                    self.rec = (
                        f"Primary category '{self.primary_category}' is saturated in portfolio. "
                        "Diversifying transformation advised."
                    )

        self.div_assessment = PortfolioDiversificationAssessment(
            primary_category=self.primary_category,
            sub_category=self.sub_category,
            archetype=self.archetype,
            category_saturation_score=self.sat_score,
            is_category_saturated=self.is_saturated,
            diversification_recommendation=self.rec,
            status=CapabilityStatus.AVAILABLE,
        )

    def _build_marginal_contribution(self) -> None:
        """Express the candidate's marginal portfolio contribution."""
        self.ortho_score = round(max(0.0, 1.0 - self.max_abs_corr), 4)
        self.marginal_contrib = MarginalPortfolioContribution(
            candidate_id=self.candidate.candidate_id,
            prior_portfolio_sharpe=round(self.comb_sharpe - self.marginal_gain, 4),
            combined_portfolio_sharpe=self.comb_sharpe,
            marginal_sharpe_gain=self.marginal_gain,
            orthogonality_score=self.ortho_score,
            diversification_ratio=self.div_ratio,
            hedging_score=self.corr_matrix.hedging_score if self.corr_matrix else 0.0,
            redundancy_penalty=self.redundancy_penalty,
            marginal_value_score=round(
                max(
                    0.0,
                    min(
                        1.0,
                        0.5
                        + 0.3 * self.marginal_gain
                        + 0.3 * self.div_ratio
                        - 0.4 * self.redundancy_penalty,
                    ),
                ),
                4,
            ),
            approximation_type="EQUAL_RISK_VOL_NORMALIZED_APPROXIMATION",
            status=self.returns_status,
        )

    def _check_observation_sufficiency(self) -> None:
        """Require enough return observations and bound portfolio correlation."""
        self.policy_min_sharpe = resolve_policy_thresholds().min_sharpe
        self.has_sufficient_obs = True
        if self.candidate_returns is not None:
            self.valid_len = len(
                [
                    r
                    for r in self.candidate_returns
                    if r is not None and not math.isnan(r)
                ]
            )
            if self.valid_len < 10:
                self.has_sufficient_obs = False

        if self.max_abs_corr > self.owner.max_portfolio_correlation and not any(
            "PORTFOLIO_CORRELATION_TOO_HIGH" in r for r in self.rejection_reasons
        ):
            self.rejection_reasons.append(
                f"PORTFOLIO_CORRELATION_TOO_HIGH:{self.max_abs_corr:.2f}>{self.owner.max_portfolio_correlation:.2f}"
            )

    def _resolve_policy_outcome(self) -> None:
        """Resolve the portfolio policy outcome from the novelty and correlation checks."""
        if not self.has_sufficient_obs:
            self.policy_outcome = PortfolioPolicyOutcome.INSUFFICIENT_DATA
            if "INSUFFICIENT_TIME_SERIES_OBSERVATIONS" not in self.rejection_reasons:
                self.rejection_reasons.append("INSUFFICIENT_TIME_SERIES_OBSERVATIONS")
        elif (
            not self.nov_check.is_novel
            or self.max_abs_corr > self.owner.max_portfolio_correlation
        ):
            self.policy_outcome = (
                PortfolioPolicyOutcome.INDIVIDUALLY_STRONG_BUT_REDUNDANT
            )
        elif self.regime_sensitive:
            self.policy_outcome = (
                PortfolioPolicyOutcome.INDIVIDUALLY_STRONG_BUT_REDUNDANT
            )
        elif self.is_saturated:
            if self.candidate_sharpe < 1.4:
                self.policy_outcome = (
                    PortfolioPolicyOutcome.INDIVIDUALLY_STRONG_BUT_REDUNDANT
                )
                if not any(
                    "FACTOR_CATEGORY_SATURATED" in r for r in self.rejection_reasons
                ):
                    self.rejection_reasons.append(
                        f"FACTOR_CATEGORY_SATURATED:{self.primary_category}"
                    )
            else:
                self.policy_outcome = (
                    PortfolioPolicyOutcome.BOTH_STRONG_AND_DIVERSIFYING
                )
        elif (
            self.candidate_sharpe >= self.policy_min_sharpe
            and self.max_abs_corr <= self.owner.max_portfolio_correlation
            and self.marginal_gain >= 0.0
        ):
            self.policy_outcome = PortfolioPolicyOutcome.BOTH_STRONG_AND_DIVERSIFYING
        elif (
            0.80 <= self.candidate_sharpe < self.policy_min_sharpe
            and self.max_abs_corr <= 0.30
            and self.div_ratio >= 0.60
            and self.marginal_gain >= 0.0
        ):
            self.policy_outcome = (
                PortfolioPolicyOutcome.INDIVIDUALLY_MODERATE_BUT_HIGHLY_DIVERSIFYING
            )
        elif self.candidate_sharpe < 1.0:
            self.policy_outcome = PortfolioPolicyOutcome.REJECTED_WEAK
            if self.existing_expressions and self.marginal_gain < 0.0:
                if not any(
                    "NEGATIVE_MARGINAL_SHARPE_GAIN" in r for r in self.rejection_reasons
                ):
                    self.rejection_reasons.append(
                        f"NEGATIVE_MARGINAL_SHARPE_GAIN:{self.marginal_gain:.3f}<0.0"
                    )
        else:
            self.policy_outcome = PortfolioPolicyOutcome.BOTH_STRONG_AND_DIVERSIFYING

    def _check_marginal_gain(self) -> None:
        """Reject negative marginal Sharpe gain and compute portfolio readiness."""
        if (
            self.existing_expressions
            and self.marginal_gain < 0.0
            and not any(
                "NEGATIVE_MARGINAL_SHARPE_GAIN" in r for r in self.rejection_reasons
            )
        ):
            self.rejection_reasons.append(
                f"NEGATIVE_MARGINAL_SHARPE_GAIN:{self.marginal_gain:.3f}<0.0"
            )

        self.is_portfolio_ready = len(
            self.rejection_reasons
        ) == 0 and self.policy_outcome in {
            PortfolioPolicyOutcome.BOTH_STRONG_AND_DIVERSIFYING,
            PortfolioPolicyOutcome.INDIVIDUALLY_MODERATE_BUT_HIGHLY_DIVERSIFYING,
        }


class LocalPortfolioNoveltyHook:
    """Honest local novelty, factor diversification, and portfolio correlation evaluator."""

    def __init__(
        self,
        min_structural_novelty: float = 0.50,
        max_portfolio_correlation: float = 0.50,
        remote_correlation_connected: bool = False,
        provider: CorrelationProvider | None = None,
    ) -> None:
        self.min_structural_novelty = min_structural_novelty
        self.max_portfolio_correlation = max_portfolio_correlation
        self.remote_correlation_connected = remote_correlation_connected
        self.provider = provider or (
            RemoteCorrelationEngineAdapter(is_connected=True)
            if remote_correlation_connected
            else LocalCorrelationEngine()
        )

    def check_novelty(
        self, candidate: AlphaCandidate, existing_expressions: Sequence[str]
    ) -> PortfolioNoveltyCheck:
        if not existing_expressions:
            return PortfolioNoveltyCheck(
                candidate_id=candidate.candidate_id,
                is_novel=True,
                structural_novelty_score=1.0,
                reason=(
                    "EMPTY_REFERENCE_PORTFOLIO; remote correlation engine not connected"
                ),
                similarity_score=0.0,
            )

        max_sim = 0.0
        most_similar_id: str | None = None
        for i, expr in enumerate(existing_expressions):
            sim = ASTDistanceCalculator.compute_similarity(candidate.expression, expr)
            if sim > max_sim:
                max_sim = sim
                most_similar_id = f"port_alpha_{i}"

        structural_novelty = round(1.0 - max_sim, 4)
        is_novel = structural_novelty >= self.min_structural_novelty

        if max_sim >= 1.0:
            reason = (
                "EXACT_EXPRESSION_DUPLICATE; "
                "STRUCTURAL_SIMILARITY_EXCEEDS_THRESHOLD:sim=1.00>=0.50"
            )
        elif is_novel:
            reason = (
                "PASSED_LOCAL_TOKEN_NOVELTY_CHECK; "
                "remote correlation engine not connected"
            )
        else:
            limit_val = 1.0 - self.min_structural_novelty
            reason = (
                f"STRUCTURAL_SIMILARITY_EXCEEDS_THRESHOLD:"
                f"sim={max_sim:.2f}>={limit_val:.2f}"
            )

        return PortfolioNoveltyCheck(
            candidate_id=candidate.candidate_id,
            is_novel=is_novel,
            structural_novelty_score=structural_novelty,
            max_correlation=None,
            correlated_alpha_id=most_similar_id,
            reason=reason,
            similarity_score=max_sim,
        )

    def assess_portfolio_fit(
        self,
        candidate: AlphaCandidate,
        existing_expressions: Sequence[str],
        candidate_sharpe: float = 0.0,
        candidate_returns: Sequence[float] | None = None,
        existing_returns_map: dict[str, Sequence[float]] | None = None,
        cartography: Any | None = None,
    ) -> PortfolioAssessment:
        return _PortfolioFitAssessment(self).run(
            candidate=candidate,
            existing_expressions=existing_expressions,
            candidate_sharpe=candidate_sharpe,
            candidate_returns=candidate_returns,
            existing_returns_map=existing_returns_map,
            cartography=cartography,
        )
