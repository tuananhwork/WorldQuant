"""Portfolio Intelligence domain models, contracts, and capability reporting.

Evaluates structural novelty, cross-alpha correlation, exposure overlap, and
incremental portfolio value without faking live WorldQuant services.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from datetime import datetime
from typing import Any, Protocol

import numpy as np

from brain_research.domain.cartography import (
    FactorCartography,
)
from brain_research.domain.models import (
    AlphaCandidate,
    ASTPrefilterResult,
    CorrelationCheckResult,
    DecorrelationCheckResult,
    SignalReturnVector,
)
from brain_research.domain.portfolio_correlation import (
    CapabilityStatus,
    CorrelationEngine,
    CorrelationProvider,
    LocalCorrelationEngine,
    PairwiseCorrelation,
    PortfolioCorrelationMatrix,
    RemoteCorrelationEngineAdapter,
    check_signal_correlation,
    compute_pnl_correlation,
)
from brain_research.domain.portfolio_fit import (
    AlphaReturnSeries,
    LocalPortfolioNoveltyHook,
    MarginalPortfolioContribution,
    PortfolioAssessment,
    PortfolioDiversificationAssessment,
    PortfolioNoveltyCheck,
    PortfolioPolicyOutcome,
)
from brain_research.domain.portfolio_vectors import (
    ASTDistanceCalculator,
    FactorVectorExtractor,
    PortfolioMatrixEngine,
)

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

    def clear(self) -> None:
        """Clear all stored return vectors."""
        self._vectors.clear()

    def __len__(self) -> int:
        return len(self._vectors)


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


def compute_ast_similarity(expr1: str, expr2: str) -> float:
    """Compute Jaccard similarity of AST token/subtrees between two expressions in [0.0, 1.0]."""
    return ASTDistanceCalculator.compute_similarity(expr1, expr2)


class _DecorrelationCheck:
    """Method-object form of `PortfolioManager.check_decorrelation`: locals become attributes, phases become methods."""

    def __init__(self, owner: "PortfolioManager") -> None:
        self.owner = owner

    def run(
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
        self.candidate = candidate
        self.portfolio = portfolio
        self.candidate_returns = candidate_returns
        self.existing_returns_map = existing_returns_map
        self.max_ast_similarity = max_ast_similarity
        self.max_correlation_threshold = max_correlation_threshold
        self.signal_memory = signal_memory
        self._resolve_candidate_and_thresholds()

        self._collect_portfolio_items()

        # --- Step 1 (Fast Pass) ---
        early = self._check_ast_similarity()
        if early is not None:
            return early

        # --- Step 2 (Detailed Pass) ---
        self._measure_return_correlation()

        early = self._reject_when_correlated()
        if early is not None:
            return early

        return DecorrelationCheckResult(
            candidate_id=self.cand_id,
            is_decorrelated=True,
            fast_pass_rejected=False,
            max_ast_similarity=round(self.max_ast_sim, 4),
            max_correlation=self.max_corr,
            correlated_alpha_id=self.corr_alpha_id
            if self.max_corr is not None
            else self.fast_pass_matched_id,
            reason="DECORRELATED",
        )

    def _resolve_candidate_and_thresholds(self) -> None:
        """Resolve candidate identity, thresholds and the signal memory."""
        self.cand_id = (
            getattr(self.candidate, "candidate_id", "candidate")
            if not isinstance(self.candidate, str)
            else "candidate"
        )
        self.cand_expr = (
            self.candidate.expression
            if hasattr(self.candidate, "expression")
            else str(self.candidate)
        )

        self.eff_ast_thresh = (
            self.max_ast_similarity
            if self.max_ast_similarity is not None
            else self.owner.max_ast_similarity
        )
        self.eff_corr_thresh = (
            self.max_correlation_threshold
            if self.max_correlation_threshold is not None
            else self.owner.max_correlation_threshold
        )
        self.mem = self.signal_memory or self.owner.signal_memory

    def _collect_portfolio_items(self) -> None:
        """Collect portfolio expressions and returns plus memorized signal vectors."""
        self.port_items: list[tuple[str, str, Any]] = []
        if isinstance(self.portfolio, dict):
            for self.k, v in self.portfolio.items():
                self.port_items.append((self.k, str(self.k), v))
        elif self.portfolio is not None:
            for self.i, self.item in enumerate(self.portfolio):
                if isinstance(self.item, str):
                    self.aid = f"port_alpha_{self.i}"
                    self.expr = self.item
                    self.rets = (
                        (
                            self.existing_returns_map.get(self.expr)
                            or self.owner._returns_cache.get(self.expr)
                        )
                        if self.existing_returns_map
                        else self.owner._returns_cache.get(self.expr)
                    )
                elif hasattr(self.item, "expression"):
                    self.aid = getattr(
                        self.item, "candidate_id", f"port_alpha_{self.i}"
                    )
                    self.expr = getattr(self.item, "expression")
                    self.rets = getattr(self.item, "returns", None) or (
                        self.existing_returns_map.get(self.expr)
                        or self.existing_returns_map.get(self.aid)
                        if self.existing_returns_map
                        else self.owner._returns_cache.get(self.aid)
                        or self.owner._returns_cache.get(self.expr)
                    )
                elif isinstance(self.item, dict):
                    self.aid = str(
                        self.item.get("candidate_id", f"port_alpha_{self.i}")
                    )
                    self.expr = str(self.item.get("expression", ""))
                    self.rets = self.item.get("returns") or (
                        self.existing_returns_map.get(self.expr)
                        or self.existing_returns_map.get(self.aid)
                        if self.existing_returns_map
                        else self.owner._returns_cache.get(self.aid)
                        or self.owner._returns_cache.get(self.expr)
                    )
                else:
                    self.aid = f"port_alpha_{self.i}"
                    self.expr = str(self.item)
                    self.rets = None
                self.port_items.append((self.aid, self.expr, self.rets))

        if self.mem:
            for self.vec in self.mem.get_all_vectors():
                if self.vec.expression and not any(
                    p[0] == self.vec.alpha_id for p in self.port_items
                ):
                    self.port_items.append(
                        (
                            self.vec.alpha_id,
                            self.vec.expression,
                            self.vec.returns_series,
                        )
                    )

    def _check_ast_similarity(self) -> DecorrelationCheckResult | None:
        """Reject candidates structurally too close to a portfolio member."""
        self.max_ast_sim = 0.0
        self.fast_pass_matched_id: str | None = None
        for self.aid, self.expr, self._ in self.port_items:
            if not self.expr:
                continue
            self.sim: float = compute_ast_similarity(self.cand_expr, self.expr)
            if self.sim > self.max_ast_sim:
                self.max_ast_sim = self.sim
                self.fast_pass_matched_id = self.aid
            if self.sim > self.eff_ast_thresh:
                return DecorrelationCheckResult(
                    candidate_id=self.cand_id,
                    is_decorrelated=False,
                    fast_pass_rejected=True,
                    max_ast_similarity=round(self.sim, 4),
                    correlated_alpha_id=self.aid,
                    reason=f"FAST_PASS_AST_SIMILARITY_EXCEEDS_THRESHOLD:sim={self.sim:.4f}>{self.eff_ast_thresh:.4f}",
                )
        return None

    def _measure_return_correlation(self) -> None:
        """Measure the maximum return correlation against portfolio and memory."""
        self.cand_rets: Any = self.candidate_returns
        if self.cand_rets is None and hasattr(self.candidate, "returns"):
            self.cand_rets = getattr(self.candidate, "returns")
        if self.cand_rets is None:
            self.cand_rets = self.owner._returns_cache.get(
                self.cand_id
            ) or self.owner._returns_cache.get(self.cand_expr)

        self.max_corr: float | None = None
        self.corr_alpha_id: str | None = None

        if self.cand_rets is not None:
            self.cand_arr = (
                self.cand_rets
                if isinstance(self.cand_rets, np.ndarray)
                else np.array(
                    [
                        np.nan if x is None or math.isnan(float(x)) else float(x)
                        for x in self.cand_rets
                    ],
                    dtype=np.float64,
                )
            )

            for self.aid, self.expr, self.rets in self.port_items:
                self.p_rets: Any = self.rets
                if self.p_rets is None and self.existing_returns_map:
                    self.p_rets = self.existing_returns_map.get(
                        self.expr
                    ) or self.existing_returns_map.get(self.aid)
                if self.p_rets is None:
                    self.p_rets = self.owner._returns_cache.get(
                        self.aid
                    ) or self.owner._returns_cache.get(self.expr)

                if self.p_rets is not None and len(self.p_rets) > 0:
                    self.r, self._, self._ = self.owner.compute_vectorized_pearson(
                        self.cand_arr,
                        self.p_rets,
                        min_obs=min(self.owner.min_observations, len(self.cand_rets)),
                    )
                    if self.r is None or math.isnan(self.r):
                        self.r = compute_pnl_correlation(
                            self.cand_rets,
                            self.p_rets,
                            method="spearman",
                            min_obs=self.owner.min_observations,
                        )
                    if self.r is not None and not math.isnan(self.r):
                        if self.max_corr is None or self.r > self.max_corr:
                            self.max_corr = self.r
                            self.corr_alpha_id = self.aid

            if self.mem and len(self.mem) > 0:
                self.sig_res = check_signal_correlation(
                    candidate_returns=self.cand_rets,
                    memory=self.mem,
                    threshold=self.eff_corr_thresh,
                    candidate_id=self.cand_id,
                )
                if self.sig_res.correlation_score > (self.max_corr or 0.0):
                    self.max_corr = self.sig_res.correlation_score
                    self.corr_alpha_id = self.sig_res.matched_alpha_id

    def _reject_when_correlated(self) -> DecorrelationCheckResult | None:
        """Reject candidates whose return correlation exceeds the threshold."""
        if self.max_corr is not None and self.max_corr > self.eff_corr_thresh:
            self.is_sig_mem = self.mem is not None and self.corr_alpha_id in [
                v.alpha_id for v in self.mem.get_all_vectors()
            ]
            self.reason_str = (
                f"SIGNAL_SELF_CORRELATION_EXCEEDED: correlation {self.max_corr:.4f} > {self.eff_corr_thresh:.4f} against alpha {self.corr_alpha_id}"
                if self.is_sig_mem
                else f"DETAILED_CORRELATION_EXCEEDS_THRESHOLD:corr={self.max_corr:.4f}>{self.eff_corr_thresh:.4f}"
            )
            return DecorrelationCheckResult(
                candidate_id=self.cand_id,
                is_decorrelated=False,
                fast_pass_rejected=False,
                max_ast_similarity=round(self.max_ast_sim, 4),
                max_correlation=self.max_corr,
                correlated_alpha_id=self.corr_alpha_id,
                reason=self.reason_str,
            )
        return None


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
        return _DecorrelationCheck(self).run(
            candidate=candidate,
            portfolio=portfolio,
            candidate_returns=candidate_returns,
            existing_returns_map=existing_returns_map,
            max_ast_similarity=max_ast_similarity,
            max_correlation_threshold=max_correlation_threshold,
            signal_memory=signal_memory,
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
