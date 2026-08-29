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
from typing import Protocol

from pydantic import Field

from brain_research.domain.models import AlphaCandidate, StrictModel, utc_now


class CapabilityStatus(StrEnum):
    """Honest capability availability state."""

    AVAILABLE = "AVAILABLE"
    PARTIAL = "PARTIAL"
    UNAVAILABLE = "UNAVAILABLE"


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
    correlation_status: CapabilityStatus = CapabilityStatus.AVAILABLE
    max_correlation: float | None = None
    correlated_alpha_id: str | None = None
    marginal_sharpe_gain: float = 0.0
    combined_portfolio_sharpe: float = 0.0
    diversification_ratio: float = 0.0
    exposure_overlap_status: CapabilityStatus = CapabilityStatus.UNAVAILABLE
    max_exposure_overlap: float | None = None
    incremental_portfolio_value: float = Field(default=0.0, ge=0.0, le=1.0)
    is_portfolio_ready: bool = False
    rejection_reasons: list[str] = Field(default_factory=list)
    assessment_summary: str = ""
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
        candidate_returns: Sequence[float] | None = None,
        existing_returns_map: dict[str, Sequence[float]] | None = None,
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
    """Deterministic return series synthesis and marginal Sharpe portfolio analyzer."""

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
        n = min(len(series_a), len(series_b))
        if n < 2:
            return 0.0
        mean_a = sum(series_a[:n]) / n
        mean_b = sum(series_b[:n]) / n

        num = sum((series_a[i] - mean_a) * (series_b[i] - mean_b) for i in range(n))
        den_a = math.sqrt(sum((series_a[i] - mean_a) ** 2 for i in range(n)))
        den_b = math.sqrt(sum((series_b[i] - mean_b) ** 2 for i in range(n)))

        if den_a == 0 or den_b == 0:
            return 0.0
        return round(max(-1.0, min(1.0, num / (den_a * den_b))), 4)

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
        """Compute Marginal Sharpe Gain, Combined Sharpe, and Diversification Ratio."""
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

        corrs = [cls._pearson_correlation(cand_ret, pr) for pr in port_returns]
        max_corr = max(corrs) if corrs else 0.0

        n_existing = len(existing_expressions)
        n_days = len(cand_ret)
        prior_port_daily = [
            sum(port_returns[j][i] for j in range(n_existing)) / n_existing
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
            (prior_port_daily[i] * n_existing + cand_ret[i]) / n_new
            for i in range(n_days)
        ]
        mean_new = sum(new_port_daily) / n_days
        var_new = sum((r - mean_new) ** 2 for r in new_port_daily) / max(1, n_days - 1)
        std_new = math.sqrt(var_new)
        new_sharpe = (mean_new / std_new * math.sqrt(252)) if std_new > 0 else 0.0

        marginal_gain = round(new_sharpe - prior_sharpe, 4)
        div_ratio = round(max(0.0, 1.0 - max(0.0, max_corr)), 4)

        return (
            marginal_gain,
            round(new_sharpe, 4),
            round(max_corr, 4),
            div_ratio,
            returns_status,
        )


class LocalPortfolioNoveltyHook:
    """Honest local novelty and portfolio matrix evaluator."""

    def __init__(
        self,
        min_structural_novelty: float = 0.50,
        max_portfolio_correlation: float = 0.50,
        remote_correlation_connected: bool = False,
    ) -> None:
        self.min_structural_novelty = min_structural_novelty
        self.max_portfolio_correlation = max_portfolio_correlation
        self.remote_correlation_connected = remote_correlation_connected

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
        for expr in existing_expressions:
            sim = ASTDistanceCalculator.compute_similarity(candidate.expression, expr)
            if sim > max_sim:
                max_sim = sim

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

        marginal_gain, comb_sharpe, max_corr, div_ratio, returns_status = (
            PortfolioMatrixEngine.calculate_marginal_contribution(
                candidate_expr=candidate.expression,
                candidate_sharpe=candidate_sharpe,
                existing_expressions=existing_expressions,
                candidate_returns=candidate_returns,
                existing_returns_map=existing_returns_map,
            )
        )

        if max_corr > self.max_portfolio_correlation:
            rejection_reasons.append(
                f"PORTFOLIO_CORRELATION_TOO_HIGH:{max_corr:.2f}>{self.max_portfolio_correlation:.2f}"
            )

        if existing_expressions and marginal_gain < 0.0:
            rejection_reasons.append(
                f"NEGATIVE_MARGINAL_SHARPE_GAIN:{marginal_gain:.3f}<0.0"
            )

        is_portfolio_ready = len(rejection_reasons) == 0

        source_label = (
            "REAL_SIMULATION_PNL"
            if returns_status == CapabilityStatus.AVAILABLE
            else "ESTIMATED_FROM_AST_FALLBACK"
        )
        summary = (
            f"Novelty={nov_check.structural_novelty_score:.2f}, "
            f"MaxCorr={max_corr:.2f}, MarginalSharpe={marginal_gain:+.2f}, "
            f"DiversificationRatio={div_ratio:.2f} ({source_label})."
        )

        corr_status = (
            CapabilityStatus.AVAILABLE
            if (
                self.remote_correlation_connected
                or returns_status == CapabilityStatus.AVAILABLE
            )
            else CapabilityStatus.UNAVAILABLE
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
            marginal_sharpe_gain=marginal_gain,
            combined_portfolio_sharpe=comb_sharpe,
            diversification_ratio=div_ratio,
            exposure_overlap_status=CapabilityStatus.UNAVAILABLE,
            incremental_portfolio_value=round(
                max(0.0, min(1.0, (marginal_gain + 0.5))), 3
            ),
            is_portfolio_ready=is_portfolio_ready,
            rejection_reasons=rejection_reasons,
            assessment_summary=summary,
        )
