"""Portfolio Intelligence domain models, contracts, and capability reporting.

Evaluates structural novelty, cross-alpha correlation, exposure overlap, and
incremental portfolio value without faking live WorldQuant services.
"""

from __future__ import annotations

import ast
import hashlib
import math
import re
from collections import Counter
from collections.abc import Sequence
from datetime import datetime
from enum import StrEnum
from typing import Any, Protocol

import numpy as np
from pydantic import Field

from brain_research.domain.cartography import (
    FactorCartography,
)
from brain_research.domain.models import (
    AlphaCandidate,
    ASTPrefilterResult,
    CorrelationCheckResult,
    DecorrelationCheckResult,
    SignalReturnVector,
    StrictModel,
    utc_now,
)
from brain_research.domain.policy_thresholds import resolve_policy_thresholds

__all__ = [
    "ASTDistanceCalculator",
    "ASTPrefilterResult",
    "CorrelationCheckResult",
    "DecorrelationCheckResult",
    "SignalReturnVector",
    "SignalCorrelationMemory",
    "compute_pnl_correlation",
    "check_signal_correlation",
    "AlphaReturnSeries",
    "CapabilityStatus",
    "CorrelationEngine",
    "CorrelationProvider",
    "FactorCartography",
    "FactorVectorExtractor",
    "LocalCorrelationEngine",
    "LocalPortfolioNoveltyHook",
    "MarginalPortfolioContribution",
    "PairwiseCorrelation",
    "PortfolioAssessment",
    "PortfolioCorrelationMatrix",
    "PortfolioDiversificationAssessment",
    "PortfolioEvaluator",
    "PortfolioManager",
    "PortfolioMatrixEngine",
    "PortfolioNoveltyCheck",
    "PortfolioPolicyOutcome",
    "RemoteCorrelationEngineAdapter",
]


class CapabilityStatus(StrEnum):
    """Honest capability availability state."""

    AVAILABLE = "AVAILABLE"
    LOCAL_APPROXIMATION = "LOCAL_APPROXIMATION"
    REMOTE_AVAILABLE = "REMOTE_AVAILABLE"
    PARTIAL = "PARTIAL"
    UNAVAILABLE = "UNAVAILABLE"
    NOT_AVAILABLE = "NOT_AVAILABLE"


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


class PairwiseCorrelation(StrictModel):
    """Pairwise correlation relationship between two alpha return series."""

    alpha_id_a: str = Field(min_length=1, max_length=128)
    alpha_id_b: str = Field(min_length=1, max_length=128)
    pearson_correlation: float | None = None
    spearman_correlation: float | None = None
    max_absolute_correlation: float = Field(default=0.0, ge=0.0, le=1.0)
    rolling_corr_mean: float | None = None
    rolling_corr_std: float | None = None
    is_regime_sensitive: bool = False
    similarity_score: float = Field(default=0.0, ge=0.0, le=1.0)
    overlap_observations: int = Field(default=0, ge=0)
    status: CapabilityStatus = CapabilityStatus.LOCAL_APPROXIMATION
    is_statistically_valid: bool = True
    reason: str = ""


class PortfolioCorrelationMatrix(StrictModel):
    """Cross-alpha correlation matrix for a candidate against existing portfolio alphas."""

    candidate_id: str = Field(min_length=1, max_length=128)
    portfolio_alpha_ids: list[str] = Field(default_factory=list)
    pairwise_correlations: dict[str, PairwiseCorrelation] = Field(default_factory=dict)
    max_correlation: float | None = None
    max_absolute_correlation: float | None = None
    max_positive_correlation: float | None = None
    max_negative_correlation: float | None = None
    orthogonality_score: float = Field(default=1.0, ge=0.0, le=1.0)
    hedging_score: float = Field(default=0.0, ge=0.0, le=1.0)
    max_correlated_alpha_id: str | None = None
    avg_correlation: float | None = None
    matrix_status: CapabilityStatus = CapabilityStatus.LOCAL_APPROXIMATION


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


class SignalCorrelationMemory:
    """Stores return vectors for approved/submitted Alphas for offline correlation estimation."""

    def __init__(self, vectors: Sequence[SignalReturnVector] | None = None) -> None:
        self._vectors: dict[str, SignalReturnVector] = {}
        if vectors:
            for vec in vectors:
                self.add_vector(vec)

    def add_return_vector(
        self,
        alpha_id: str,
        expression: str,
        returns: Sequence[float],
        submitted_at: datetime | str | None = None,
        status: str = "SUBMITTED",
    ) -> SignalReturnVector:
        """Add a return vector to memory."""
        clean_returns: list[float] = []
        for x in returns:
            if x is not None:
                try:
                    val = float(x)
                    if not math.isnan(val):
                        clean_returns.append(val)
                    else:
                        clean_returns.append(0.0)
                except ValueError, TypeError:
                    clean_returns.append(0.0)
            else:
                clean_returns.append(0.0)

        vec = SignalReturnVector(
            alpha_id=alpha_id,
            expression=expression,
            returns_series=clean_returns,
            submitted_at=submitted_at,
            status=status,
        )
        self._vectors[alpha_id] = vec
        return vec

    def add_vector(self, vector: SignalReturnVector) -> None:
        """Add an existing SignalReturnVector to memory."""
        self._vectors[vector.alpha_id] = vector

    def get_all_vectors(self) -> list[SignalReturnVector]:
        """Return all stored SignalReturnVectors."""
        return list(self._vectors.values())

    def get_vector(self, alpha_id: str) -> SignalReturnVector | None:
        """Retrieve a vector by alpha_id."""
        return self._vectors.get(alpha_id)

    def clear(self) -> None:
        """Clear all stored return vectors."""
        self._vectors.clear()

    def __len__(self) -> int:
        return len(self._vectors)


def compute_pnl_correlation(
    returns_a: Sequence[float],
    returns_b: Sequence[float],
    method: str = "pearson",
    min_obs: int = 10,
) -> float:
    """Compute time-series correlation (Spearman or Pearson) between two return vectors.

    Handles unequal vector lengths, NaNs, Nones, and degenerate constant series.
    Returns 0.0 if correlation cannot be calculated.
    """
    a, b = CorrelationEngine.align_series(returns_a, returns_b)
    n = len(a)
    if n < 2:
        return 0.0

    eff_min_obs = min(min_obs, n)
    if method.lower() == "pearson":
        corr, _, _ = CorrelationEngine.pearson(a, b, min_obs=eff_min_obs)
    else:
        corr, _, _ = CorrelationEngine.spearman(a, b, min_obs=eff_min_obs)

    if corr is None or math.isnan(corr):
        return 0.0
    return float(corr)


def check_signal_correlation(
    candidate_returns: Sequence[float],
    memory: SignalCorrelationMemory,
    threshold: float = 0.65,
    method: str = "pearson",
    candidate_id: str = "candidate",
) -> CorrelationCheckResult:
    """Evaluate candidate_returns against all return vectors in SignalCorrelationMemory.

    If any stored alpha correlation exceeds threshold (default 0.65), returns is_decorrelated=False
    with matched_alpha_id, correlation_score, and reason="SIGNAL_SELF_CORRELATION_EXCEEDED".
    """
    max_corr = 0.0
    matched_id: str | None = None

    for vec in memory.get_all_vectors():
        if not vec.returns_series:
            continue
        corr = compute_pnl_correlation(
            candidate_returns, vec.returns_series, method=method
        )
        if corr > max_corr:
            max_corr = corr
            matched_id = vec.alpha_id
        if corr > threshold:
            return CorrelationCheckResult(
                candidate_id=candidate_id,
                is_decorrelated=False,
                matched_alpha_id=vec.alpha_id,
                correlation_score=round(corr, 4),
                reason=f"SIGNAL_SELF_CORRELATION_EXCEEDED: correlation {corr:.4f} > {threshold:.4f} against alpha {vec.alpha_id}",
            )

    return CorrelationCheckResult(
        candidate_id=candidate_id,
        is_decorrelated=True,
        matched_alpha_id=matched_id,
        correlation_score=round(max_corr, 4),
        reason="SIGNAL_DECORRELATED" if len(memory) > 0 else "NO_MEMORY_VECTORS",
    )


class CorrelationEngine:
    """Pure Python numerical correlation calculations supporting Pearson, Spearman, and rolling stability."""

    MIN_OBSERVATIONS: int = 10

    @classmethod
    def align_series(
        cls, series_a: Sequence[float], series_b: Sequence[float]
    ) -> tuple[list[float], list[float]]:
        """Align two series by removing pairs where either value is null/NaN."""
        aligned_a: list[float] = []
        aligned_b: list[float] = []
        n = min(len(series_a), len(series_b))
        for i in range(n):
            va = series_a[i]
            vb = series_b[i]
            if (
                va is not None
                and vb is not None
                and not math.isnan(va)
                and not math.isnan(vb)
            ):
                aligned_a.append(float(va))
                aligned_b.append(float(vb))
        return aligned_a, aligned_b

    @classmethod
    def pearson(
        cls,
        series_a: Sequence[float],
        series_b: Sequence[float],
        min_obs: int = MIN_OBSERVATIONS,
    ) -> tuple[float | None, int, str]:
        """Compute Pearson correlation coefficient."""
        a, b = cls.align_series(series_a, series_b)
        n = len(a)
        if n < min_obs:
            return None, n, f"INSUFFICIENT_OBSERVATIONS:{n}<{min_obs}"

        mean_a = sum(a) / n
        mean_b = sum(b) / n

        num = sum((a[i] - mean_a) * (b[i] - mean_b) for i in range(n))
        den_a = math.sqrt(sum((a[i] - mean_a) ** 2 for i in range(n)))
        den_b = math.sqrt(sum((b[i] - mean_b) ** 2 for i in range(n)))

        if den_a == 0.0 or den_b == 0.0:
            return 0.0, n, "DEGENERATE_CONSTANT_SERIES"

        r = num / (den_a * den_b)
        r_clamped = max(-1.0, min(1.0, r))
        return round(r_clamped, 4), n, "OK"

    @classmethod
    def _rank_array(cls, values: list[float]) -> list[float]:
        """Assign fractional ranks to values, averaging ties."""
        n = len(values)
        if n == 0:
            return []
        indexed = sorted(enumerate(values), key=lambda x: x[1])
        ranks = [0.0] * n

        i = 0
        while i < n:
            j = i
            while j < n - 1 and math.isclose(
                indexed[j][1], indexed[j + 1][1], abs_tol=1e-12
            ):
                j += 1
            avg_rank = (i + j + 2) / 2.0
            for k in range(i, j + 1):
                ranks[indexed[k][0]] = avg_rank
            i = j + 1
        return ranks

    @classmethod
    def spearman(
        cls,
        series_a: Sequence[float],
        series_b: Sequence[float],
        min_obs: int = MIN_OBSERVATIONS,
    ) -> tuple[float | None, int, str]:
        """Compute Spearman rank correlation coefficient."""
        a, b = cls.align_series(series_a, series_b)
        n = len(a)
        if n < min_obs:
            return None, n, f"INSUFFICIENT_OBSERVATIONS:{n}<{min_obs}"

        rank_a = cls._rank_array(a)
        rank_b = cls._rank_array(b)

        r, _, reason = cls.pearson(rank_a, rank_b, min_obs=min_obs)
        return r, n, reason

    @classmethod
    def rolling_correlation(
        cls,
        series_a: Sequence[float],
        series_b: Sequence[float],
        window: int = 30,
        min_obs: int = 10,
    ) -> list[float]:
        """Compute rolling Pearson correlation values over sub-windows."""
        a, b = cls.align_series(series_a, series_b)
        n = len(a)
        if n < window or window < min_obs:
            return []

        corrs: list[float] = []
        for start in range(0, n - window + 1):
            sub_a = a[start : start + window]
            sub_b = b[start : start + window]
            r, _, _ = cls.pearson(sub_a, sub_b, min_obs=min_obs)
            if r is not None:
                corrs.append(r)
        return corrs

    @classmethod
    def compute_stability(
        cls,
        series_a: Sequence[float],
        series_b: Sequence[float],
        window: int = 30,
    ) -> tuple[float | None, float | None, bool]:
        """Compute rolling correlation mean, std, and regime sensitivity flag."""
        rc = cls.rolling_correlation(series_a, series_b, window=window)
        if not rc:
            return None, None, False

        mean_rc = sum(rc) / len(rc)
        if len(rc) > 1:
            var_rc = sum((x - mean_rc) ** 2 for x in rc) / (len(rc) - 1)
            std_rc = math.sqrt(max(0.0, var_rc))
        else:
            std_rc = 0.0

        min_rc = min(rc)
        max_rc = max(rc)
        is_sensitive = std_rc > 0.30 or (min_rc < -0.30 and max_rc > 0.30)
        return round(mean_rc, 4), round(std_rc, 4), is_sensitive


class CorrelationProvider(Protocol):
    """Interface contract for alpha return correlation providers."""

    def get_capability_status(self) -> CapabilityStatus: ...

    def compute_pairwise(
        self,
        series_a: AlphaReturnSeries,
        series_b: AlphaReturnSeries,
        similarity_score: float = 0.0,
    ) -> PairwiseCorrelation: ...

    def compute_matrix(
        self,
        candidate: AlphaReturnSeries,
        portfolio: dict[str, AlphaReturnSeries],
        similarity_map: dict[str, float] | None = None,
    ) -> PortfolioCorrelationMatrix: ...


class LocalCorrelationEngine:
    """Local provider using numerical Pearson, Spearman, and rolling stability analysis."""

    def __init__(self, min_obs: int = 10) -> None:
        self.min_obs = min_obs

    def get_capability_status(self) -> CapabilityStatus:
        return CapabilityStatus.LOCAL_APPROXIMATION

    def compute_pairwise(
        self,
        series_a: AlphaReturnSeries,
        series_b: AlphaReturnSeries,
        similarity_score: float = 0.0,
    ) -> PairwiseCorrelation:
        pearson_r, n, p_reason = CorrelationEngine.pearson(
            series_a.returns, series_b.returns, min_obs=self.min_obs
        )
        spearman_r, _, s_reason = CorrelationEngine.spearman(
            series_a.returns, series_b.returns, min_obs=self.min_obs
        )
        r_mean, r_std, is_sensitive = CorrelationEngine.compute_stability(
            series_a.returns, series_b.returns
        )

        is_valid = pearson_r is not None
        status = (
            CapabilityStatus.LOCAL_APPROXIMATION
            if is_valid
            else CapabilityStatus.NOT_AVAILABLE
        )
        reason = p_reason if not is_valid else "OK"

        p_abs = abs(pearson_r) if pearson_r is not None else 0.0
        s_abs = abs(spearman_r) if spearman_r is not None else 0.0
        max_abs = round(max(p_abs, s_abs), 4)

        return PairwiseCorrelation(
            alpha_id_a=series_a.alpha_id,
            alpha_id_b=series_b.alpha_id,
            pearson_correlation=pearson_r,
            spearman_correlation=spearman_r,
            max_absolute_correlation=max_abs,
            rolling_corr_mean=r_mean,
            rolling_corr_std=r_std,
            is_regime_sensitive=is_sensitive,
            similarity_score=similarity_score,
            overlap_observations=n,
            status=status,
            is_statistically_valid=is_valid,
            reason=reason,
        )

    def compute_matrix(
        self,
        candidate: AlphaReturnSeries,
        portfolio: dict[str, AlphaReturnSeries],
        similarity_map: dict[str, float] | None = None,
    ) -> PortfolioCorrelationMatrix:
        if not portfolio:
            return PortfolioCorrelationMatrix(
                candidate_id=candidate.alpha_id,
                portfolio_alpha_ids=[],
                pairwise_correlations={},
                max_correlation=None,
                max_absolute_correlation=None,
                max_positive_correlation=None,
                max_negative_correlation=None,
                orthogonality_score=1.0,
                hedging_score=0.0,
                max_correlated_alpha_id=None,
                avg_correlation=None,
                matrix_status=CapabilityStatus.LOCAL_APPROXIMATION,
            )

        pairwise: dict[str, PairwiseCorrelation] = {}
        valid_corrs: list[float] = []
        valid_abs_corrs: list[float] = []
        max_c: float | None = None
        max_alpha_id: str | None = None
        sim_map = similarity_map or {}

        for alpha_id, port_series in portfolio.items():
            sim = sim_map.get(alpha_id, 0.0)
            pw = self.compute_pairwise(candidate, port_series, similarity_score=sim)
            pairwise[alpha_id] = pw

            if pw.pearson_correlation is not None:
                corr_val = pw.pearson_correlation
                valid_corrs.append(corr_val)
                valid_abs_corrs.append(abs(corr_val))
                if max_c is None or corr_val > max_c:
                    max_c = corr_val
                    max_alpha_id = alpha_id

        max_abs = max(valid_abs_corrs) if valid_abs_corrs else None
        max_pos = max([c for c in valid_corrs if c > 0], default=None)
        max_neg = min([c for c in valid_corrs if c < 0], default=None)
        avg_c = round(sum(valid_corrs) / len(valid_corrs), 4) if valid_corrs else None
        ortho = round(1.0 - (max_abs or 0.0), 4)
        hedge = (
            round(min(1.0, abs(max_neg)), 4)
            if (max_neg is not None and abs(max_neg) <= 0.70)
            else 0.0
        )
        status = (
            CapabilityStatus.LOCAL_APPROXIMATION
            if valid_corrs
            else CapabilityStatus.NOT_AVAILABLE
        )

        return PortfolioCorrelationMatrix(
            candidate_id=candidate.alpha_id,
            portfolio_alpha_ids=list(portfolio.keys()),
            pairwise_correlations=pairwise,
            max_correlation=max_c,
            max_absolute_correlation=max_abs,
            max_positive_correlation=max_pos,
            max_negative_correlation=max_neg,
            orthogonality_score=ortho,
            hedging_score=hedge,
            max_correlated_alpha_id=max_alpha_id,
            avg_correlation=avg_c,
            matrix_status=status,
        )


class RemoteCorrelationEngineAdapter:
    """Honest adapter boundary for WorldQuant remote correlation service.

    When the remote service is not connected, exposes NOT_AVAILABLE and does not
    fabricate remote data.
    """

    def __init__(self, is_connected: bool = False) -> None:
        self.is_connected = is_connected

    def get_capability_status(self) -> CapabilityStatus:
        return (
            CapabilityStatus.REMOTE_AVAILABLE
            if self.is_connected
            else CapabilityStatus.NOT_AVAILABLE
        )

    def compute_pairwise(
        self,
        series_a: AlphaReturnSeries,
        series_b: AlphaReturnSeries,
        similarity_score: float = 0.0,
    ) -> PairwiseCorrelation:
        if not self.is_connected:
            return PairwiseCorrelation(
                alpha_id_a=series_a.alpha_id,
                alpha_id_b=series_b.alpha_id,
                pearson_correlation=None,
                spearman_correlation=None,
                max_absolute_correlation=0.0,
                similarity_score=similarity_score,
                overlap_observations=0,
                status=CapabilityStatus.NOT_AVAILABLE,
                is_statistically_valid=False,
                reason="WORLDQUANT_REMOTE_CORRELATION_API_NOT_CONNECTED",
            )
        raise NotImplementedError("Remote WorldQuant API integration not connected")

    def compute_matrix(
        self,
        candidate: AlphaReturnSeries,
        portfolio: dict[str, AlphaReturnSeries],
        similarity_map: dict[str, float] | None = None,
    ) -> PortfolioCorrelationMatrix:
        return PortfolioCorrelationMatrix(
            candidate_id=candidate.alpha_id,
            portfolio_alpha_ids=list(portfolio.keys()),
            pairwise_correlations={
                aid: self.compute_pairwise(candidate, pseries)
                for aid, pseries in portfolio.items()
            },
            max_correlation=None,
            max_absolute_correlation=None,
            max_positive_correlation=None,
            max_negative_correlation=None,
            orthogonality_score=1.0,
            hedging_score=0.0,
            max_correlated_alpha_id=None,
            avg_correlation=None,
            matrix_status=CapabilityStatus.NOT_AVAILABLE,
        )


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
        candidate_returns: Sequence[float] | None = None,
        existing_returns_map: dict[str, Sequence[float]] | None = None,
        cartography: Any | None = None,
    ) -> PortfolioAssessment:
        """Perform multi-dimensional portfolio intelligence assessment."""
        ...


class ASTDistanceCalculator:
    """Computes AST structural distance & Weisfeiler-Lehman kernel."""

    COMMUTATIVE_OPS = {"Add", "Mult", "add", "multiply"}

    @classmethod
    def _parse_and_canonicalize(cls, expr: str, abstract_constants: bool = True) -> str:
        """Parse formula into a canonicalized normalized string representation."""
        try:
            tree = ast.parse(expr.strip(), mode="eval")
            return cls._canonicalize_node(
                tree.body, abstract_constants=abstract_constants
            )
        except Exception:
            tokens = [
                "CONST"
                if (abstract_constants and re.match(r"^\d+(\.\d+)?$", t))
                else t.lower()
                for t in re.findall(r"[A-Za-z0-9_.]+", expr)
                if t.strip()
            ]
            return " ".join(tokens)

    @classmethod
    def _canonicalize_node(cls, node: ast.AST, abstract_constants: bool = True) -> str:
        if isinstance(node, ast.BinOp):
            op_name = node.op.__class__.__name__
            left_str = cls._canonicalize_node(
                node.left, abstract_constants=abstract_constants
            )
            right_str = cls._canonicalize_node(
                node.right, abstract_constants=abstract_constants
            )
            if op_name in cls.COMMUTATIVE_OPS:
                children = sorted([left_str, right_str])
                return f"({children[0]} {op_name} {children[1]})"
            return f"({left_str} {op_name} {right_str})"
        elif isinstance(node, ast.Call):
            func_name = cls._canonicalize_node(
                node.func, abstract_constants=abstract_constants
            )
            args_str = [
                cls._canonicalize_node(a, abstract_constants=abstract_constants)
                for a in node.args
            ]
            if func_name.lower() in cls.COMMUTATIVE_OPS and len(args_str) == 2:
                args_str = sorted(args_str)
            fn_lower = func_name.lower()
            if args_str and fn_lower in ("zscore", "abs", "rank"):
                first_arg = args_str[0]
                first_lower = first_arg.lower()
                if (
                    first_lower.startswith("group_zscore(")
                    or first_lower.startswith("group_rank(")
                    or (fn_lower == "zscore" and first_lower.startswith("zscore("))
                    or (fn_lower == "abs" and first_lower.startswith("abs("))
                    or (fn_lower == "rank" and first_lower.startswith("rank("))
                ):
                    return first_arg
            return f"{func_name}({','.join(args_str)})"
        elif isinstance(node, ast.Name):
            return node.id.lower()
        elif isinstance(node, ast.Constant):
            if abstract_constants and isinstance(node.value, (int, float)):
                return "CONST"
            return str(node.value)
        elif isinstance(node, ast.UnaryOp):
            operand_str = cls._canonicalize_node(
                node.operand, abstract_constants=abstract_constants
            )
            return f"{node.op.__class__.__name__}({operand_str})"
        return ast.dump(node)

    @classmethod
    def _extract_subtrees(cls, expr: str, abstract_constants: bool = True) -> list[str]:
        """Extract multiset of canonical subtree representations."""
        subtrees: list[str] = []
        try:
            tree = ast.parse(expr.strip(), mode="eval")
            ast_types = (ast.BinOp, ast.Call, ast.Name, ast.Constant, ast.UnaryOp)
            for subnode in ast.walk(tree):
                if isinstance(subnode, ast_types):
                    subtrees.append(
                        cls._canonicalize_node(
                            subnode, abstract_constants=abstract_constants
                        )
                    )
        except Exception:
            subtrees = [
                "CONST"
                if (abstract_constants and re.match(r"^\d+(\.\d+)?$", t))
                else t.lower()
                for t in re.findall(r"[A-Za-z0-9_.]+", expr)
                if t.strip()
            ]
        return subtrees

    @classmethod
    def compute_similarity(
        cls, expr1: str, expr2: str, abstract_constants: bool = True
    ) -> float:
        """Compute Weisfeiler-Lehman multiset Jaccard similarity in [0.0, 1.0]."""
        subtrees1 = cls._extract_subtrees(expr1, abstract_constants=abstract_constants)
        subtrees2 = cls._extract_subtrees(expr2, abstract_constants=abstract_constants)

        c1 = Counter(subtrees1)
        c2 = Counter(subtrees2)

        intersection = sum((c1 & c2).values())
        union = sum((c1 | c2).values())

        if union == 0:
            return 1.0 if expr1.strip().lower() == expr2.strip().lower() else 0.0
        return round(intersection / union, 4)

    @classmethod
    def compute_distance(
        cls, expr1: str, expr2: str, abstract_constants: bool = True
    ) -> float:
        """Compute structural distance: 1.0 - similarity."""
        return round(
            max(
                0.0,
                min(
                    1.0,
                    1.0
                    - cls.compute_similarity(
                        expr1, expr2, abstract_constants=abstract_constants
                    ),
                ),
            ),
            4,
        )


def compute_ast_similarity(expr1: str, expr2: str) -> float:
    """Compute Jaccard similarity of AST token/subtrees between two expressions in [0.0, 1.0]."""
    return ASTDistanceCalculator.compute_similarity(expr1, expr2)


class PortfolioManager:
    """Manages portfolio decorrelation checks with AST Pre-filtering (Fast Pass)
    and vectorized time-series correlation analysis (Detailed Pass).
    """

    def __init__(
        self,
        max_ast_similarity: float = 0.70,
        max_correlation_threshold: float = 0.65,
        min_observations: int = 10,
        signal_memory: SignalCorrelationMemory | None = None,
    ) -> None:
        self.max_ast_similarity = max_ast_similarity
        self.max_correlation_threshold = max_correlation_threshold
        self.min_observations = min_observations
        self.signal_memory = signal_memory or SignalCorrelationMemory()
        self._returns_cache: dict[str, np.ndarray[Any, Any]] = {}
        self._known_portfolio_expressions: dict[str, str] = {}

    def hydrate_known_expressions(
        self, expressions_map: dict[str, str] | Sequence[str]
    ) -> int:
        """Hydrate known submitted portfolio expressions for fast AST offline pre-filtering."""
        if isinstance(expressions_map, dict):
            self._known_portfolio_expressions.update(expressions_map)
        else:
            for i, expr in enumerate(expressions_map):
                self._known_portfolio_expressions[f"port_alpha_{i}"] = expr
        return len(self._known_portfolio_expressions)

    def get_known_portfolio_expressions(self) -> dict[str, str]:
        """Return the dictionary of known submitted portfolio expressions."""
        return dict(self._known_portfolio_expressions)

    def prefilter_candidate_offline(
        self,
        candidate_expr: str,
        max_ast_similarity: float | None = None,
        candidate_id: str = "candidate",
    ) -> ASTPrefilterResult:
        """Offline Fast Pass: check AST similarity against all known submitted portfolio alphas."""
        return self.prefilter_ast(
            candidate_expr=candidate_expr,
            portfolio_exprs=self._known_portfolio_expressions,
            max_ast_similarity=max_ast_similarity,
            candidate_id=candidate_id,
        )

    def cache_returns(
        self, key_or_id: str, returns: Sequence[float]
    ) -> np.ndarray[Any, Any]:
        """Cache float returns as a 1D NumPy array."""
        arr = np.array(
            [
                np.nan if x is None or math.isnan(float(x)) else float(x)
                for x in returns
            ],
            dtype=np.float64,
        )
        self._returns_cache[key_or_id] = arr
        return arr

    def get_cached_returns(self, key_or_id: str) -> np.ndarray[Any, Any] | None:
        """Retrieve cached return array if present."""
        return self._returns_cache.get(key_or_id)

    @staticmethod
    def compute_vectorized_pearson(
        series_a: Sequence[float] | np.ndarray[Any, Any],
        series_b: Sequence[float] | np.ndarray[Any, Any],
        min_obs: int = 10,
    ) -> tuple[float | None, int, str]:
        """Compute Pearson correlation coefficient using NumPy vectorization."""
        a = (
            series_a
            if isinstance(series_a, np.ndarray)
            else np.array(
                [
                    np.nan if x is None or math.isnan(float(x)) else float(x)
                    for x in series_a
                ],
                dtype=np.float64,
            )
        )
        b = (
            series_b
            if isinstance(series_b, np.ndarray)
            else np.array(
                [
                    np.nan if x is None or math.isnan(float(x)) else float(x)
                    for x in series_b
                ],
                dtype=np.float64,
            )
        )

        n = min(len(a), len(b))
        if n < min_obs:
            return None, n, f"INSUFFICIENT_OBSERVATIONS:{n}<{min_obs}"

        a_slice = a[:n]
        b_slice = b[:n]

        valid_mask = ~np.isnan(a_slice) & ~np.isnan(b_slice)
        n_valid = int(np.sum(valid_mask))
        if n_valid < min_obs:
            return None, n_valid, f"INSUFFICIENT_OBSERVATIONS:{n_valid}<{min_obs}"

        a_v = a_slice[valid_mask]
        b_v = b_slice[valid_mask]

        a_mean = float(np.mean(a_v))
        b_mean = float(np.mean(b_v))
        a_centered = a_v - a_mean
        b_centered = b_v - b_mean

        var_a = float(np.sum(a_centered**2))
        var_b = float(np.sum(b_centered**2))

        if var_a == 0.0 or var_b == 0.0:
            return 0.0, n_valid, "DEGENERATE_CONSTANT_SERIES"

        r = float(np.dot(a_centered, b_centered) / math.sqrt(var_a * var_b))
        r_clamped = max(-1.0, min(1.0, r))
        return round(r_clamped, 4), n_valid, "OK"

    def prefilter_ast(
        self,
        candidate_expr: str,
        portfolio_exprs: Sequence[str] | dict[str, str],
        max_ast_similarity: float | None = None,
        candidate_id: str = "candidate",
    ) -> ASTPrefilterResult:
        """Step 1 (Fast Pass): Evaluate AST similarity against portfolio expressions."""
        eff_threshold = (
            max_ast_similarity
            if max_ast_similarity is not None
            else self.max_ast_similarity
        )
        max_sim = 0.0
        matched_id: str | None = None

        items: list[tuple[str, str]]
        if isinstance(portfolio_exprs, dict):
            items = [(k, v) for k, v in portfolio_exprs.items()]
        else:
            items = [(f"port_alpha_{i}", e) for i, e in enumerate(portfolio_exprs)]

        for aid, expr in items:
            sim = compute_ast_similarity(candidate_expr, expr)
            if sim > max_sim:
                max_sim = sim
                matched_id = aid
            if sim > eff_threshold:
                return ASTPrefilterResult(
                    candidate_id=candidate_id,
                    passed_fast_pass=False,
                    max_ast_similarity=round(sim, 4),
                    matched_alpha_id=aid,
                    reason=f"FAST_PASS_AST_SIMILARITY_EXCEEDS_THRESHOLD:sim={sim:.4f}>{eff_threshold:.4f}",
                )

        return ASTPrefilterResult(
            candidate_id=candidate_id,
            passed_fast_pass=True,
            max_ast_similarity=round(max_sim, 4),
            matched_alpha_id=matched_id,
            reason="PASSED_FAST_PASS",
        )

    def check_signal_correlation(
        self,
        candidate_returns: Sequence[float],
        memory: SignalCorrelationMemory | None = None,
        threshold: float | None = None,
        method: str = "pearson",
        candidate_id: str = "candidate",
    ) -> CorrelationCheckResult:
        """Evaluate candidate_returns against SignalCorrelationMemory."""
        mem = memory if memory is not None else self.signal_memory
        thresh = threshold if threshold is not None else self.max_correlation_threshold
        return check_signal_correlation(
            candidate_returns=candidate_returns,
            memory=mem,
            threshold=thresh,
            method=method,
            candidate_id=candidate_id,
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
        """Offline pre-flight decorrelation evaluation.
        Step 1 (AST Fast Filter): AST similarity > 0.85 -> Reject immediately.
        Step 2 (Offline PnL Correlation Proxy): Spearman/Pearson correlation > 0.65 -> Reject with SIGNAL_SELF_CORRELATION_EXCEEDED.
        """
        mem = signal_memory or (
            portfolio
            if isinstance(portfolio, SignalCorrelationMemory)
            else self.signal_memory
        )
        port_seq = (
            portfolio if not isinstance(portfolio, SignalCorrelationMemory) else None
        )

        return self.check_decorrelation(
            candidate=candidate,
            portfolio=port_seq if port_seq is not None else [],
            candidate_returns=candidate_returns,
            existing_returns_map=existing_returns_map,
            max_ast_similarity=max_ast_similarity,
            max_correlation_threshold=max_correlation_threshold,
            signal_memory=mem,
        )

    def check_decorrelation(
        self,
        candidate: AlphaCandidate | str,
        portfolio: Sequence[AlphaCandidate | str]
        | dict[str, Sequence[float]]
        | Sequence[dict[str, Any]]
        | None = None,
        candidate_returns: Sequence[float] | None = None,
        existing_returns_map: dict[str, Sequence[float]] | None = None,
        max_ast_similarity: float | None = None,
        max_correlation_threshold: float | None = None,
        signal_memory: SignalCorrelationMemory | None = None,
    ) -> DecorrelationCheckResult:
        """Run 2-stage decorrelation check: Fast Pass (AST) -> Detailed Pass (Time-series)."""
        cand_id = (
            getattr(candidate, "candidate_id", "candidate")
            if not isinstance(candidate, str)
            else "candidate"
        )
        cand_expr = (
            candidate.expression if hasattr(candidate, "expression") else str(candidate)
        )

        eff_ast_thresh = (
            max_ast_similarity
            if max_ast_similarity is not None
            else self.max_ast_similarity
        )
        eff_corr_thresh = (
            max_correlation_threshold
            if max_correlation_threshold is not None
            else self.max_correlation_threshold
        )
        mem = signal_memory or self.signal_memory

        port_items: list[tuple[str, str, Any]] = []
        if isinstance(portfolio, dict):
            for k, v in portfolio.items():
                port_items.append((k, str(k), v))
        elif portfolio is not None:
            for i, item in enumerate(portfolio):
                if isinstance(item, str):
                    aid = f"port_alpha_{i}"
                    expr = item
                    rets = (
                        (
                            existing_returns_map.get(expr)
                            or self._returns_cache.get(expr)
                        )
                        if existing_returns_map
                        else self._returns_cache.get(expr)
                    )
                elif hasattr(item, "expression"):
                    aid = getattr(item, "candidate_id", f"port_alpha_{i}")
                    expr = getattr(item, "expression")
                    rets = getattr(item, "returns", None) or (
                        existing_returns_map.get(expr) or existing_returns_map.get(aid)
                        if existing_returns_map
                        else self._returns_cache.get(aid)
                        or self._returns_cache.get(expr)
                    )
                elif isinstance(item, dict):
                    aid = str(item.get("candidate_id", f"port_alpha_{i}"))
                    expr = str(item.get("expression", ""))
                    rets = item.get("returns") or (
                        existing_returns_map.get(expr) or existing_returns_map.get(aid)
                        if existing_returns_map
                        else self._returns_cache.get(aid)
                        or self._returns_cache.get(expr)
                    )
                else:
                    aid = f"port_alpha_{i}"
                    expr = str(item)
                    rets = None
                port_items.append((aid, expr, rets))

        if mem:
            for vec in mem.get_all_vectors():
                if vec.expression and not any(p[0] == vec.alpha_id for p in port_items):
                    port_items.append(
                        (vec.alpha_id, vec.expression, vec.returns_series)
                    )

        # --- Step 1 (Fast Pass) ---
        max_ast_sim = 0.0
        fast_pass_matched_id: str | None = None
        for aid, expr, _ in port_items:
            if not expr:
                continue
            sim = compute_ast_similarity(cand_expr, expr)
            if sim > max_ast_sim:
                max_ast_sim = sim
                fast_pass_matched_id = aid
            if sim > eff_ast_thresh:
                return DecorrelationCheckResult(
                    candidate_id=cand_id,
                    is_decorrelated=False,
                    fast_pass_rejected=True,
                    max_ast_similarity=round(sim, 4),
                    correlated_alpha_id=aid,
                    reason=f"FAST_PASS_AST_SIMILARITY_EXCEEDS_THRESHOLD:sim={sim:.4f}>{eff_ast_thresh:.4f}",
                )

        # --- Step 2 (Detailed Pass) ---
        cand_rets: Any = candidate_returns
        if cand_rets is None and hasattr(candidate, "returns"):
            cand_rets = getattr(candidate, "returns")
        if cand_rets is None:
            cand_rets = self._returns_cache.get(cand_id) or self._returns_cache.get(
                cand_expr
            )

        max_corr: float | None = None
        corr_alpha_id: str | None = None

        if cand_rets is not None:
            cand_arr = (
                cand_rets
                if isinstance(cand_rets, np.ndarray)
                else np.array(
                    [
                        np.nan if x is None or math.isnan(float(x)) else float(x)
                        for x in cand_rets
                    ],
                    dtype=np.float64,
                )
            )

            for aid, expr, rets in port_items:
                p_rets: Any = rets
                if p_rets is None and existing_returns_map:
                    p_rets = existing_returns_map.get(expr) or existing_returns_map.get(
                        aid
                    )
                if p_rets is None:
                    p_rets = self._returns_cache.get(aid) or self._returns_cache.get(
                        expr
                    )

                if p_rets is not None and len(p_rets) > 0:
                    r, _, _ = self.compute_vectorized_pearson(
                        cand_arr,
                        p_rets,
                        min_obs=min(self.min_observations, len(cand_rets)),
                    )
                    if r is None or math.isnan(r):
                        r = compute_pnl_correlation(
                            cand_rets,
                            p_rets,
                            method="spearman",
                            min_obs=self.min_observations,
                        )
                    if r is not None and not math.isnan(r):
                        if max_corr is None or r > max_corr:
                            max_corr = r
                            corr_alpha_id = aid

            if mem and len(mem) > 0:
                sig_res = check_signal_correlation(
                    candidate_returns=cand_rets,
                    memory=mem,
                    threshold=eff_corr_thresh,
                    candidate_id=cand_id,
                )
                if sig_res.correlation_score > (max_corr or 0.0):
                    max_corr = sig_res.correlation_score
                    corr_alpha_id = sig_res.matched_alpha_id

        if max_corr is not None and max_corr > eff_corr_thresh:
            is_sig_mem = mem is not None and corr_alpha_id in [
                v.alpha_id for v in mem.get_all_vectors()
            ]
            reason_str = (
                f"SIGNAL_SELF_CORRELATION_EXCEEDED: correlation {max_corr:.4f} > {eff_corr_thresh:.4f} against alpha {corr_alpha_id}"
                if is_sig_mem
                else f"DETAILED_CORRELATION_EXCEEDS_THRESHOLD:corr={max_corr:.4f}>{eff_corr_thresh:.4f}"
            )
            return DecorrelationCheckResult(
                candidate_id=cand_id,
                is_decorrelated=False,
                fast_pass_rejected=False,
                max_ast_similarity=round(max_ast_sim, 4),
                max_correlation=max_corr,
                correlated_alpha_id=corr_alpha_id,
                reason=reason_str,
            )

        return DecorrelationCheckResult(
            candidate_id=cand_id,
            is_decorrelated=True,
            fast_pass_rejected=False,
            max_ast_similarity=round(max_ast_sim, 4),
            max_correlation=max_corr,
            correlated_alpha_id=corr_alpha_id
            if max_corr is not None
            else fast_pass_matched_id,
            reason="DECORRELATED",
        )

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
        """Return True if candidate passes both Fast Pass and Detailed Pass decorrelation checks."""
        res = self.check_decorrelation(
            candidate=candidate,
            portfolio=portfolio,
            candidate_returns=candidate_returns,
            existing_returns_map=existing_returns_map,
            max_ast_similarity=max_ast_similarity,
            max_correlation_threshold=max_correlation_threshold,
        )
        return res.is_decorrelated


class FactorVectorExtractor:
    """Extracts semantic factor vectors across economic and statistical dimensions."""

    CATEGORIES = {
        "price": ["close", "open", "high", "low", "vwap", "returns", "price"],
        "volume": ["volume", "turnover", "adv20", "sharesout", "adv"],
        "valuation": [
            "pe",
            "pb",
            "ps",
            "pcf",
            "ev_ebitda",
            "book_value",
            "dividend_yield",
        ],
        "quality": [
            "roe",
            "roa",
            "roic",
            "gross_margin",
            "net_margin",
            "asset_turnover",
            "debt_equity",
        ],
        "sentiment": [
            "target_price",
            "eps_est_revisions",
            "recommendation",
            "earnings_surprise",
        ],
        "risk": ["historical_volatility", "iv_skew", "atr", "beta", "downside_risk"],
        "macro": [
            "yield_spread",
            "crude_oil",
            "sector_etf_flows",
            "inflation_rate",
            "gdp",
        ],
        "ts_op": [
            "ts_decay_linear",
            "ts_mean",
            "ts_delta",
            "ts_std_dev",
            "ts_rank",
            "ts_max",
            "ts_min",
        ],
        "cross_op": ["rank", "group_rank", "group_neutralize", "group_zscore"],
        "math_op": [
            "multiply",
            "divide",
            "add",
            "subtract",
            "log",
            "sqrt",
            "abs",
            "power",
        ],
    }

    @classmethod
    def extract_vector(cls, expr: str) -> dict[str, float]:
        """Extract normalized frequency vector across factor categories."""
        tokens = [t.lower() for t in re.findall(r"[A-Za-z0-9_.]+", expr) if t.strip()]

        vector: dict[str, float] = {}
        for cat, keywords in cls.CATEGORIES.items():
            count = sum(
                1 for t in tokens if t in keywords or any(kw in t for kw in keywords)
            )
            vector[cat] = float(count)

        total_mag = math.sqrt(sum(v * v for v in vector.values()))
        if total_mag > 0:
            for cat in vector:
                vector[cat] = round(vector[cat] / total_mag, 4)
        return vector

    @classmethod
    def compute_cosine_similarity(
        cls, vec1: dict[str, float], vec2: dict[str, float]
    ) -> float:
        """Compute cosine similarity between two factor feature vectors."""
        dot = sum(vec1.get(k, 0.0) * vec2.get(k, 0.0) for k in cls.CATEGORIES)
        mag1 = math.sqrt(sum(v * v for v in vec1.values()))
        mag2 = math.sqrt(sum(v * v for v in vec2.values()))
        if mag1 == 0 or mag2 == 0:
            return 0.0
        return round(max(0.0, min(1.0, dot / (mag1 * mag2))), 4)


class PortfolioMatrixEngine:
    """Deterministic return series synthesis and equal-weighted risk-normalized portfolio analyzer."""

    @classmethod
    def _synthesize_returns(
        cls,
        expression: str,
        base_sharpe: float = 1.5,
        n_days: int = 252,
    ) -> list[float]:
        """Synthesize deterministic daily return series calibrated to expression AST."""
        canonical = ASTDistanceCalculator._parse_and_canonicalize(expression)
        seed_int = int(hashlib.md5(canonical.encode("utf-8")).hexdigest()[:8], 16)

        daily_mu = (base_sharpe * 0.15) / math.sqrt(252)
        daily_sigma = 0.15 / math.sqrt(252)

        returns: list[float] = []
        state = seed_int
        for _ in range(n_days):
            state = (1103515245 * state + 12345) % (2**31)
            u1 = (state + 1) / (2**31 + 1)
            state = (1103515245 * state + 12345) % (2**31)
            u2 = (state + 1) / (2**31 + 1)
            log_u1 = math.log(max(1e-12, u1))
            z = math.sqrt(-2.0 * log_u1) * math.cos(2.0 * math.pi * u2)
            ret = daily_mu + daily_sigma * z
            returns.append(ret)
        return returns

    @classmethod
    def _pearson_correlation(
        cls, series_a: list[float], series_b: list[float]
    ) -> float:
        r, _, _ = CorrelationEngine.pearson(series_a, series_b, min_obs=2)
        return r if r is not None else 0.0

    @classmethod
    def calculate_marginal_contribution(
        cls,
        candidate_expr: str,
        candidate_sharpe: float,
        existing_expressions: Sequence[str],
        candidate_returns: Sequence[float] | None = None,
        existing_returns_map: dict[str, Sequence[float]] | None = None,
        base_sharpe: float = 1.4,
    ) -> tuple[float, float, float, float, CapabilityStatus]:
        """Compute Marginal Sharpe Gain, Combined Sharpe, and Orthogonality-based Diversification Ratio.

        Note: Uses an equal-weighted, volatility-normalized portfolio approximation (each alpha
        is scaled to 15% target annual volatility before combining).
        """
        has_real_returns = (
            candidate_returns is not None
            and existing_returns_map is not None
            and all(e in existing_returns_map for e in existing_expressions)
        )

        if not existing_expressions:
            status = (
                CapabilityStatus.AVAILABLE
                if candidate_returns is not None
                else CapabilityStatus.PARTIAL
            )
            return (candidate_sharpe, candidate_sharpe, 0.0, 1.0, status)

        if has_real_returns and candidate_returns and existing_returns_map:
            cand_ret = list(candidate_returns)
            port_returns = [list(existing_returns_map[e]) for e in existing_expressions]
            returns_status = CapabilityStatus.AVAILABLE
        else:
            cand_ret = cls._synthesize_returns(candidate_expr, candidate_sharpe)
            port_returns = [
                cls._synthesize_returns(e, base_sharpe) for e in existing_expressions
            ]
            returns_status = CapabilityStatus.PARTIAL

        if port_returns:
            min_len = min(len(cand_ret), *(len(r) for r in port_returns))
            cand_ret = cand_ret[:min_len]
            port_returns = [r[:min_len] for r in port_returns]

        # Volatility normalization to 15% target annual volatility
        target_daily_vol = 0.15 / math.sqrt(252)

        def _norm(s: list[float]) -> list[float]:
            m = sum(s) / len(s) if s else 0.0
            var = sum((x - m) ** 2 for x in s) / max(1, len(s) - 1)
            std = math.sqrt(var)
            if std <= 1e-8:
                return [0.0] * len(s)
            scale = target_daily_vol / std
            return [x * scale for x in s]

        cand_norm = _norm(cand_ret)
        port_norm = [_norm(r) for r in port_returns]

        corrs = [cls._pearson_correlation(cand_ret, pr) for pr in port_returns]
        abs_corrs = [abs(c) for c in corrs]

        max_abs_corr = max(abs_corrs) if abs_corrs else 0.0

        n_existing = len(existing_expressions)
        n_days = len(cand_norm)

        prior_port_daily = [
            sum(port_norm[j][i] for j in range(n_existing)) / n_existing
            for i in range(n_days)
        ]
        mean_prior = sum(prior_port_daily) / n_days
        denom = max(1, n_days - 1)
        var_prior = sum((r - mean_prior) ** 2 for r in prior_port_daily) / denom
        std_prior = math.sqrt(var_prior)
        prior_sharpe = (
            (mean_prior / std_prior * math.sqrt(252)) if std_prior > 0 else 0.0
        )

        n_new = n_existing + 1
        new_port_daily = [
            (prior_port_daily[i] * n_existing + cand_norm[i]) / n_new
            for i in range(n_days)
        ]
        mean_new = sum(new_port_daily) / n_days
        var_new = sum((r - mean_new) ** 2 for r in new_port_daily) / denom
        std_new = math.sqrt(var_new)
        new_sharpe = (mean_new / std_new * math.sqrt(252)) if std_new > 0 else 0.0

        marginal_gain = round(new_sharpe - prior_sharpe, 4)
        div_ratio = round(max(0.0, 1.0 - max_abs_corr), 4)

        return (
            marginal_gain,
            round(new_sharpe, 4),
            round(max_abs_corr, 4),
            div_ratio,
            returns_status,
        )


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
        nov_check = self.check_novelty(candidate, existing_expressions)
        rejection_reasons: list[str] = []

        if not nov_check.is_novel:
            rejection_reasons.append(nov_check.reason)

        cand_vec = FactorVectorExtractor.extract_vector(candidate.expression)
        sem_similarities = [
            FactorVectorExtractor.compute_cosine_similarity(
                cand_vec, FactorVectorExtractor.extract_vector(e)
            )
            for e in existing_expressions
        ]
        max_sem_sim = max(sem_similarities) if sem_similarities else 0.0
        semantic_novelty = round(1.0 - max_sem_sim, 4)

        # Extract Return Series if available
        cand_series = AlphaReturnSeries(
            alpha_id=candidate.candidate_id,
            expression=candidate.expression,
            returns=list(candidate_returns) if candidate_returns is not None else [],
            source=(
                CapabilityStatus.AVAILABLE
                if candidate_returns is not None
                else CapabilityStatus.LOCAL_APPROXIMATION
            ),
        )

        port_series_map: dict[str, AlphaReturnSeries] = {}
        sim_map: dict[str, float] = {}
        for i, expr in enumerate(existing_expressions):
            aid = f"port_alpha_{i}"
            rets = existing_returns_map.get(expr, []) if existing_returns_map else []
            port_series_map[aid] = AlphaReturnSeries(
                alpha_id=aid,
                expression=expr,
                returns=list(rets),
                source=(
                    CapabilityStatus.AVAILABLE
                    if rets
                    else CapabilityStatus.LOCAL_APPROXIMATION
                ),
            )
            sim_map[aid] = ASTDistanceCalculator.compute_similarity(
                candidate.expression, expr
            )

        # Compute Correlation Matrix using provider if candidate_returns provided
        if (
            candidate_returns is not None
            and existing_returns_map
            and all(e in existing_returns_map for e in existing_expressions)
        ):
            corr_matrix = self.provider.compute_matrix(
                cand_series, port_series_map, similarity_map=sim_map
            )
        else:
            corr_matrix = None

        marginal_gain, comb_sharpe, max_abs_corr, div_ratio, returns_status = (
            PortfolioMatrixEngine.calculate_marginal_contribution(
                candidate_expr=candidate.expression,
                candidate_sharpe=candidate_sharpe,
                existing_expressions=existing_expressions,
                candidate_returns=candidate_returns,
                existing_returns_map=existing_returns_map,
            )
        )

        regime_sensitive = False
        if corr_matrix:
            if corr_matrix.max_absolute_correlation is not None:
                max_abs_corr = corr_matrix.max_absolute_correlation
            correlated_id = corr_matrix.max_correlated_alpha_id
            max_corr = corr_matrix.max_correlation
            avg_corr = corr_matrix.avg_correlation
            regime_sensitive = any(
                pw.is_regime_sensitive
                for pw in corr_matrix.pairwise_correlations.values()
            )
        else:
            max_corr = max_abs_corr
            avg_corr = max_corr
            correlated_id = nov_check.correlated_alpha_id

        if regime_sensitive:
            if "UNSTABLE_REGIME_SENSITIVE_CORRELATION" not in rejection_reasons:
                rejection_reasons.append("UNSTABLE_REGIME_SENSITIVE_CORRELATION")

        # Redundancy penalty takes into account maximum absolute correlation and AST similarity
        max_sim = nov_check.similarity_score
        redundancy_penalty = round(
            max(0.0, min(1.0, max_abs_corr * 0.6 + max_sim * 0.4)), 4
        )

        # Factor Diversification Assessment
        primary_category = None
        sub_category = None
        archetype = None
        is_saturated = False
        sat_score = 0.0
        rec = "Category underexplored; favorable for portfolio entry."

        if cartography is not None:
            if hasattr(cartography, "get_archetype"):
                archetype = cartography.get_archetype(candidate.expression)
            if hasattr(cartography, "get_sub_category"):
                sub_category = cartography.get_sub_category(candidate.expression)
            if hasattr(cartography, "infer_category"):
                primary_category = cartography.infer_category(candidate.expression)
            if primary_category and hasattr(
                cartography, "get_category_saturation_score"
            ):
                sat_score = cartography.get_category_saturation_score(primary_category)
                is_saturated = cartography.is_category_saturated(primary_category)
                if is_saturated:
                    rec = (
                        f"Primary category '{primary_category}' is saturated in portfolio. "
                        "Diversifying transformation advised."
                    )

        div_assessment = PortfolioDiversificationAssessment(
            primary_category=primary_category,
            sub_category=sub_category,
            archetype=archetype,
            category_saturation_score=sat_score,
            is_category_saturated=is_saturated,
            diversification_recommendation=rec,
            status=CapabilityStatus.AVAILABLE,
        )

        ortho_score = round(max(0.0, 1.0 - max_abs_corr), 4)
        marginal_contrib = MarginalPortfolioContribution(
            candidate_id=candidate.candidate_id,
            prior_portfolio_sharpe=round(comb_sharpe - marginal_gain, 4),
            combined_portfolio_sharpe=comb_sharpe,
            marginal_sharpe_gain=marginal_gain,
            orthogonality_score=ortho_score,
            diversification_ratio=div_ratio,
            hedging_score=corr_matrix.hedging_score if corr_matrix else 0.0,
            redundancy_penalty=redundancy_penalty,
            marginal_value_score=round(
                max(
                    0.0,
                    min(
                        1.0,
                        0.5
                        + 0.3 * marginal_gain
                        + 0.3 * div_ratio
                        - 0.4 * redundancy_penalty,
                    ),
                ),
                4,
            ),
            approximation_type="EQUAL_RISK_VOL_NORMALIZED_APPROXIMATION",
            status=returns_status,
        )

        # Evaluate Policy Outcome
        policy_min_sharpe = resolve_policy_thresholds().min_sharpe
        has_sufficient_obs = True
        if candidate_returns is not None:
            valid_len = len(
                [r for r in candidate_returns if r is not None and not math.isnan(r)]
            )
            if valid_len < 10:
                has_sufficient_obs = False

        if max_abs_corr > self.max_portfolio_correlation and not any(
            "PORTFOLIO_CORRELATION_TOO_HIGH" in r for r in rejection_reasons
        ):
            rejection_reasons.append(
                f"PORTFOLIO_CORRELATION_TOO_HIGH:{max_abs_corr:.2f}>{self.max_portfolio_correlation:.2f}"
            )

        if not has_sufficient_obs:
            policy_outcome = PortfolioPolicyOutcome.INSUFFICIENT_DATA
            if "INSUFFICIENT_TIME_SERIES_OBSERVATIONS" not in rejection_reasons:
                rejection_reasons.append("INSUFFICIENT_TIME_SERIES_OBSERVATIONS")
        elif not nov_check.is_novel or max_abs_corr > self.max_portfolio_correlation:
            policy_outcome = PortfolioPolicyOutcome.INDIVIDUALLY_STRONG_BUT_REDUNDANT
        elif regime_sensitive:
            policy_outcome = PortfolioPolicyOutcome.INDIVIDUALLY_STRONG_BUT_REDUNDANT
        elif is_saturated:
            if candidate_sharpe < 1.4:
                policy_outcome = (
                    PortfolioPolicyOutcome.INDIVIDUALLY_STRONG_BUT_REDUNDANT
                )
                if not any("FACTOR_CATEGORY_SATURATED" in r for r in rejection_reasons):
                    rejection_reasons.append(
                        f"FACTOR_CATEGORY_SATURATED:{primary_category}"
                    )
            else:
                policy_outcome = PortfolioPolicyOutcome.BOTH_STRONG_AND_DIVERSIFYING
        elif (
            candidate_sharpe >= policy_min_sharpe
            and max_abs_corr <= self.max_portfolio_correlation
            and marginal_gain >= 0.0
        ):
            policy_outcome = PortfolioPolicyOutcome.BOTH_STRONG_AND_DIVERSIFYING
        elif (
            0.80 <= candidate_sharpe < policy_min_sharpe
            and max_abs_corr <= 0.30
            and div_ratio >= 0.60
            and marginal_gain >= 0.0
        ):
            policy_outcome = (
                PortfolioPolicyOutcome.INDIVIDUALLY_MODERATE_BUT_HIGHLY_DIVERSIFYING
            )
        elif candidate_sharpe < 1.0:
            policy_outcome = PortfolioPolicyOutcome.REJECTED_WEAK
            if existing_expressions and marginal_gain < 0.0:
                if not any(
                    "NEGATIVE_MARGINAL_SHARPE_GAIN" in r for r in rejection_reasons
                ):
                    rejection_reasons.append(
                        f"NEGATIVE_MARGINAL_SHARPE_GAIN:{marginal_gain:.3f}<0.0"
                    )
        else:
            policy_outcome = PortfolioPolicyOutcome.BOTH_STRONG_AND_DIVERSIFYING

        if (
            existing_expressions
            and marginal_gain < 0.0
            and not any("NEGATIVE_MARGINAL_SHARPE_GAIN" in r for r in rejection_reasons)
        ):
            rejection_reasons.append(
                f"NEGATIVE_MARGINAL_SHARPE_GAIN:{marginal_gain:.3f}<0.0"
            )

        is_portfolio_ready = len(rejection_reasons) == 0 and policy_outcome in {
            PortfolioPolicyOutcome.BOTH_STRONG_AND_DIVERSIFYING,
            PortfolioPolicyOutcome.INDIVIDUALLY_MODERATE_BUT_HIGHLY_DIVERSIFYING,
        }

        if self.remote_correlation_connected:
            corr_status = CapabilityStatus.REMOTE_AVAILABLE
        elif returns_status == CapabilityStatus.AVAILABLE:
            corr_status = CapabilityStatus.LOCAL_APPROXIMATION
        else:
            corr_status = CapabilityStatus.UNAVAILABLE

        source_label = (
            "REAL_SIMULATION_PNL"
            if returns_status == CapabilityStatus.AVAILABLE
            else "AST_SIMILARITY_FALLBACK"
        )
        summary = (
            f"Novelty={nov_check.structural_novelty_score:.2f}, "
            f"MaxAbsCorr={max_abs_corr:.2f}, MarginalSharpe={marginal_gain:+.2f}, "
            f"DiversificationRatio={div_ratio:.2f}, PolicyOutcome={policy_outcome.value} ({source_label})."
        )

        return PortfolioAssessment(
            candidate_id=candidate.candidate_id,
            expression=candidate.expression,
            structural_novelty_score=nov_check.structural_novelty_score,
            is_structurally_novel=nov_check.is_novel,
            structural_novelty_status=CapabilityStatus.AVAILABLE,
            semantic_novelty_score=semantic_novelty,
            correlation_status=corr_status,
            max_correlation=max_corr,
            max_absolute_correlation=max_abs_corr,
            avg_correlation=avg_corr,
            correlated_alpha_id=correlated_id,
            marginal_sharpe_gain=marginal_gain,
            combined_portfolio_sharpe=comb_sharpe,
            diversification_ratio=div_ratio,
            redundancy_penalty=redundancy_penalty,
            exposure_overlap_status=CapabilityStatus.UNAVAILABLE,
            incremental_portfolio_value=round(
                max(0.0, min(1.0, (marginal_gain + 0.5))), 3
            ),
            is_portfolio_ready=is_portfolio_ready,
            policy_outcome=policy_outcome,
            correlation_matrix=corr_matrix,
            marginal_contribution=marginal_contrib,
            diversification_assessment=div_assessment,
            rejection_reasons=rejection_reasons,
            assessment_summary=summary,
        )
