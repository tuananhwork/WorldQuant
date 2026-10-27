"""Portfolio correlation: CapabilityStatus, PairwiseCorrelation, PortfolioCorrelationMatrix, compute_pnl_correlation and related definitions."""

from __future__ import annotations

import math
from collections.abc import Sequence
from enum import StrEnum
from typing import TYPE_CHECKING, Protocol

from pydantic import Field

from brain_research.domain.models import CorrelationCheckResult
from brain_research.domain.models_core import StrictModel

if TYPE_CHECKING:
    from brain_research.domain.portfolio import SignalCorrelationMemory
    from brain_research.domain.portfolio_fit import AlphaReturnSeries


class CapabilityStatus(StrEnum):
    """Honest capability availability state."""

    AVAILABLE = "AVAILABLE"
    LOCAL_APPROXIMATION = "LOCAL_APPROXIMATION"
    REMOTE_AVAILABLE = "REMOTE_AVAILABLE"
    PARTIAL = "PARTIAL"
    UNAVAILABLE = "UNAVAILABLE"
    NOT_AVAILABLE = "NOT_AVAILABLE"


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
