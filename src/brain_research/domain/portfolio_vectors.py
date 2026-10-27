"""Portfolio vectors: ASTDistanceCalculator, FactorVectorExtractor, PortfolioMatrixEngine."""

from __future__ import annotations

import ast
import hashlib
import math
import re
from collections import Counter
from collections.abc import Sequence

from brain_research.domain.portfolio_correlation import (
    CapabilityStatus,
    CorrelationEngine,
)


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
