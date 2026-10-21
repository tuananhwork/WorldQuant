"""Financial taxonomies, mathematical primitives, turnover heuristics, and cross-dataset pairing."""

from __future__ import annotations

import re as _re
from typing import Any

from brain_research.domain.alpha import BrainCatalog, ExpressionCompiler

OPERATOR_FAMILIES: dict[str, set[str]] = {
    "smoothing_decay": {
        "ts_decay_linear",
        "ts_decay_exp_window",
        "ts_mean",
        "ts_sum",
        "ts_product",
    },
    "time_series_stats": {
        "ts_zscore",
        "ts_std_dev",
        "ts_rank",
        "ts_regression",
        "ts_corr",
        "ts_covariance",
        "ts_skewness",
        "ts_kurtosis",
        "ts_av_diff",
        "ts_delta",
        "ts_delay",
        "ts_scale",
        "ts_quantile",
        "ts_theilsen",
        "ts_argmax",
        "ts_argmin",
        "ts_min",
        "ts_max",
        "days_from_last_change",
    },
    "group_cross_sectional": {
        "group_rank",
        "group_neutralize",
        "group_zscore",
        "group_scale",
        "group_mean",
        "group_median",
        "group_std_dev",
        "group_sum",
        "group_max",
        "group_min",
        "densify",
        "rank",
        "zscore",
        "scale",
        "normalize",
        "quantile",
        "vector_neut",
    },
    "robust_bounding": {
        "winsorize",
        "clip",
        "bucket",
        "signed_power",
        "purify",
        "round",
        "truncate",
        "sign",
    },
    "logical_conditional": {
        "trade_when",
        "if_else",
        "greater",
        "less",
        "greater_equal",
        "less_equal",
        "equal",
        "not_equal",
        "is_nan",
        "is_finite",
    },
    "arithmetic": {
        "add",
        "subtract",
        "multiply",
        "divide",
        "sqrt",
        "log",
        "exp",
        "abs",
        "power",
        "min",
        "max",
        "reverse",
        "inverse",
    },
}

FUNDAMENTAL_TAXONOMY: dict[str, list[str]] = {
    "leverage_assets": [
        "divide(liability_field, add(abs(asset_field), epsilon))",
        "divide(working_capital_field, add(abs(asset_field), epsilon))",
        "divide(retained_earnings_field, add(abs(asset_field), epsilon))",
    ],
    "cashflow_profit": [
        "divide(capex_field, add(abs(equity_field), epsilon))",
        "divide(cashflow_op_field, add(abs(asset_field), epsilon))",
        "divide(ebitda_field, add(abs(asset_field), epsilon))",
        "divide(gross_profit_field, add(abs(asset_field), epsilon))",
    ],
    "efficiency_turnover": [
        "divide(inventory_field, add(abs(equity_field), epsilon))",
        "divide(sales_field, add(abs(asset_field), epsilon))",
        "divide(sales_field, add(abs(liability_field), epsilon))",
    ],
}


def generate_technical_drivers(
    n: int = 10,
    catalog: BrainCatalog | None = None,
    signals: list[str] | None = None,
) -> list[str]:
    """Return explicit technical drivers (no fixed formulas), returning [] when signals omitted.

    Validates explicit signals with catalog when provided.
    """
    if isinstance(n, (list, tuple, set)):
        if (
            catalog is not None
            and isinstance(catalog, BrainCatalog)
            and signals is None
        ):
            signals = list(n)
        elif signals is None:
            signals = list(n)
            catalog = None
        n = 10
    del n
    if not signals:
        return []
    candidates = list(dict.fromkeys(signals))
    if catalog is None:
        return candidates
    compiler = ExpressionCompiler(catalog)
    return [s for s in candidates if compiler.validate(s).valid]


def generate_taxonomy_expressions(
    catalog: BrainCatalog | None = None,
    expressions: list[str] | None = None,
    taxonomy_ratios: list[str] | dict[str, list[str]] | None = None,
    technical_signals: list[str] | None = None,
    *,
    paired_expressions: list[str] | None = None,
    paired: list[str] | None = None,
    **kwargs: Any,
) -> list[str]:
    """Return explicit taxonomy expressions; fail closed returning [] if no explicit candidates.

    Validates explicit expressions against the catalog when provided.
    """
    if isinstance(catalog, (list, tuple, set)):
        if isinstance(expressions, BrainCatalog):
            catalog, expressions = expressions, list(catalog)
        else:
            if expressions is None:
                expressions = list(catalog)
            catalog = None

    candidates: list[str] = []
    if expressions:
        candidates.extend(expressions)
    effective_paired = paired_expressions or paired or []
    if effective_paired:
        candidates.extend(effective_paired)
    if taxonomy_ratios:
        if isinstance(taxonomy_ratios, dict):
            for r_list in taxonomy_ratios.values():
                if isinstance(r_list, (list, tuple, set)):
                    candidates.extend(str(r) for r in r_list)
        elif isinstance(taxonomy_ratios, (list, tuple, set)):
            candidates.extend(str(r) for r in taxonomy_ratios)
    if technical_signals:
        if isinstance(technical_signals, (list, tuple, set)):
            candidates.extend(str(s) for s in technical_signals)

    candidates = list(dict.fromkeys(candidates))
    if not candidates:
        return []
    if catalog is None:
        return candidates
    compiler = ExpressionCompiler(catalog)
    return [expr for expr in candidates if compiler.validate(expr).valid]


def estimate_turnover_risk(expression: str) -> str:
    """Estimate turnover risk from expression structure. Returns LOW/MEDIUM/HIGH."""
    low = expression.lower()
    has_decay = (
        "ts_decay_linear" in low
        or "ts_mean" in low
        or "ts_decay_exp_window" in low
        or "trade_when" in low
    )

    # Extract decay window if present
    decay_window = 0

    def _extract_window(func_name: str) -> int:
        max_w = 0
        for m in _re.finditer(rf"\b{func_name}\s*\(", low):
            depth = 1
            comma_idx = None
            i = m.end()
            while i < len(low) and depth:
                if low[i] == "(":
                    depth += 1
                elif low[i] == ")":
                    depth -= 1
                    if depth == 0:
                        break
                elif low[i] == "," and depth == 1:
                    comma_idx = i
                i += 1
            if comma_idx is not None:
                last_arg = low[comma_idx + 1 : i].strip()
                if last_arg.isdigit():
                    max_w = max(max_w, int(last_arg))
        return max_w

    decay_window = max(
        _extract_window("ts_decay_linear"),
        _extract_window("ts_mean"),
        _extract_window("ts_decay_exp_window"),
    )

    # 1. Lookback window extraction across all time-series operators
    ts_windows: list[int] = []
    for m in _re.finditer(r"\bts_[a-z0-9_]+\s*\(", low):
        depth = 1
        comma_idx = None
        i = m.end()
        while i < len(low) and depth:
            if low[i] == "(":
                depth += 1
            elif low[i] == ")":
                depth -= 1
                if depth == 0:
                    break
            elif low[i] == "," and depth == 1:
                comma_idx = i
            i += 1
        if comma_idx is not None:
            last_arg = low[comma_idx + 1 : i].strip()
            if last_arg.isdigit():
                ts_windows.append(int(last_arg))

    # High-frequency signals without smoothing
    raw_price_signals = any(
        p in low
        for p in [
            "close-open",
            "close - open",
            "open-close",
            "subtract(close,open)",
            "subtract(close, open)",
        ]
    )
    uses_ts_delay = "ts_delay" in low

    # 2. Fundamental indicators have naturally very low turnover -> LOW unless paired with short time-series window (< 20)
    fundamental_indicators = {
        "sales",
        "assets",
        "liabilities",
        "net_income",
        "ebitda",
        "equity",
        "eps",
        "operating_income",
        "cash",
    }
    tokens = set(_re.findall(r"\b[a-z_][a-z0-9_]*\b", low))
    has_short_ts = bool(ts_windows and all(w < 20 for w in ts_windows))
    if (tokens & fundamental_indicators) and not raw_price_signals:
        if has_short_ts and not has_decay:
            return "MEDIUM"
        return "LOW"

    # 3. Time-series operators with lookback window >= 20 -> LOW
    if any(w >= 20 for w in ts_windows) or decay_window >= 10:
        return "LOW"

    # 4. Daily price / returns signals without smoothing or lookback -> HIGH
    price_tokens = {"close", "open", "high", "low", "vwap", "returns", "price"}
    if not has_decay:
        if raw_price_signals or (uses_ts_delay and any(p in low for p in price_tokens)):
            return "HIGH"
        if (tokens & price_tokens) and not any(w >= 5 for w in ts_windows):
            return "HIGH"

    if decay_window >= 5:
        return "MEDIUM"

    return "MEDIUM"


DATASET_SAMPLING_WEIGHTS: dict[str, float] = {
    "FUNDAMENTAL_BASIC": 0.30,
    "ANALYST_ESTIMATES": 0.25,
    "FINANCIAL_RATIOS": 0.20,
    "ESG_SUSTAINABILITY": 0.10,
    "NEWS_SENTIMENT": 0.10,
    "MICROSTRUCTURE_SHORT": 0.05,
}

FIELD_MAPPINGS: dict[str, str] = {
    "free_cash_flow": "fcf",
    "fcf": "free_cash_flow",
    "book_value": "bookvalue",
    "bookvalue": "book_value",
    "pe": "fnd_pe",
    "fnd_pe": "pe",
    "pb": "fnd_pb",
    "fnd_pb": "pb",
    "roe": "fnd_roe",
    "fnd_roe": "roe",
    "roa": "fnd_roa",
    "fnd_roa": "roa",
    "debt_to_equity": "fnd_debt_to_equity",
    "fnd_debt_to_equity": "debt_to_equity",
    "current_ratio": "fnd_current_ratio",
    "fnd_current_ratio": "current_ratio",
    "eps": "est_eps",
    "est_eps": "eps",
    "sentiment_score": "sent_sentiment_score",
    "sent_sentiment_score": "sentiment_score",
    "news_count": "news_volume",
    "news_volume": "news_count",
    "turnover": "turnover_ratio",
    "turnover_ratio": "turnover",
}


class CrossDatasetPairingEngine:
    """Combines alternative, analyst estimates, financial ratios, ESG, news sentiment,
    and microstructure fields with technical signals across multiple mathematical archetypes.
    """

    @staticmethod
    def _prioritize(candidates: list[str], priority_list: list[str]) -> list[str]:
        res: list[str] = []
        for p in priority_list:
            if p in candidates and p not in res:
                res.append(p)
        for c in candidates:
            if c not in res:
                res.append(c)
        return res

    @staticmethod
    def generate_paired_expressions(
        catalog: BrainCatalog | None = None,
        expressions: list[str] | None = None,
    ) -> list[str]:
        """Return only explicit paired expressions validated by the active catalog."""
        candidates = list(dict.fromkeys(expressions or []))
        if not candidates:
            return []
        if catalog is None:
            return candidates
        compiler = ExpressionCompiler(catalog)
        return [expr for expr in candidates if compiler.validate(expr).valid]


ABSTRACT_MATH_PRIMITIVES: str = (
    "ABSTRACT QUANTITATIVE MATHEMATICAL PRINCIPLES:\n"
    "1. Scale Invariance & Dimensionless Normalization: Raw fundamental, volume, and price metrics have heterogeneous units and heavy-tailed distributions. Extensive accounting metrics—both balance-sheet stocks and operational flow measures—must be scaled via division or ratio against an appropriate scale anchor before cross-sectional standardization; subtracting raw z-scores or ranks of extensive variables does not compute a ratio and distorts firm-scale comparability. Transform measures into dimensionless representations before combining or outputting, ensuring uniform capital allocation across the universe and avoiding concentrated weights.\n"
    "2. Dynamic Rate of Change vs Static Levels: Low-frequency accounting statements update quarterly, creating step-function time series if used as static levels. To construct continuous predictive signals, evaluate time-series rate of change (e.g. multi-period historical deltas, acceleration, or dispersion relative to historical variance) rather than static un-decayed levels.\n"
    "3. Signal Persistence & Turnover Alignment: Match temporal filtering and lookback horizons to the economic holding period of the hypothesis. Smoothing high-frequency components reduces uncompensated transaction churn and elevates portfolio Fitness.\n"
    "4. Regime & Anomaly Conditioning: Market anomalies often manifest during specific regimes like volume climaxes, volatility spikes, or price-volume dislocations. Conditioning signal strength or activation on market regimes increases signal-to-noise ratio and boosts risk-adjusted returns (Sharpe).\n"
    "5. Compact Signal Focus: Construct each candidate expression around a focused, economically cohesive core signal of 2 to 3 fields with AST depth <= 5 rather than combining all available fields into a single monolithic expression. Compact interactions maximize signal-to-noise ratio.\n"
    "6. Cross-Dataset Exploration: Consider field combinations across available catalog categories when supported by the evidence; do not privilege a fixed dataset or archetype.\n"
    "7. Density and Backfill: Treat densify, densification, ts_backfill, group_backfill, and backfill as catalog-governed data handling choices; validate field compatibility and let observed diagnostics inform selection.\n"
    "8. Weight Dispersion & Anti-Concentration: Ensure uniform capital distribution across the active universe by utilizing cross-sectional grouping, ranking, or distribution bounding rather than unconstrained single-stock magnitude scaling at root to eliminate CONCENTRATED_WEIGHT violations.\n"
    "9. Fitness Optimization & Turnover Balance: Maximize the return-to-turnover ratio (Fitness = Sharpe * sqrt(|Returns| / max(Turnover, 0.125))) by pairing strong annual return magnitude with calibrated temporal smoothing, maintaining turnover within policy thresholds (accounting for the 12.5% formula denominator floor) to avoid the turnover penalty.\n"
    "10. Sub-Universe Robustness & Anti-Size Bias: Ensure alpha signal variance does not concentrate solely on large-cap stocks so performance remains robust across liquid sub-universes. Avoid size-inverting transformations on market capitalization or total assets that disproportionately shift capital to illiquid micro-caps, and utilize group neutralization to ensure structural profitability transfers cleanly to liquid subsets.\n"
    "11. Directional Hypothesis Symmetry: Market anomalies can manifest as underreaction drift (momentum / persistent drift) or overreaction exhaustion (reversal / mean reversion). Critically evaluate whether the economic thesis implies positive drift or contrarian exhaustion to ensure the sign and trade direction of the alpha match institutional market behavior.\n"
    "12. QUANTILE SPACE CONSERVATION & ANTI-DEGENERACY: Product Degeneracy Warning: Multiplying multiple normalized uniform rank variables sequentially concentrates distribution mass exponentially toward zero, severely distorting portfolio tail breadth and creating asymmetric Long/Short position counts. When interacting multiple orthogonal factor dimensions, utilize algebraic combinations that conserve cross-sectional dispersion across both tails (such as additive normalization, conditional regime gating, or relative spreads) to maintain balanced portfolio breadth across sub-universes."
)

EXPLORATION_DIVERSITY_GUIDANCE: str = (
    "EXPLORATION AND DIVERSITY GUIDANCE:\n"
    "Explore varied mathematical formulations and cross-category field combinations supported by catalog metadata.\n"
    "ORTHOGONAL INTRA-BATCH EXPLORATION:\n"
    "When generating candidate expressions for a hypothesis, vary the mathematical formulation across the batch to cover distinct analytical angles:\n"
    "- Angle A: Divergence / Spread / Ratio (comparing cross-sectional dislocation between related metrics).\n"
    "- Angle B: Time-Series Rate of Change / Trend Acceleration (capturing dynamic trajectory and momentum).\n"
    "- Angle C: Statistical Anomaly / Historical Dispersion (identifying extreme dislocations relative to rolling baseline variance).\n"
    "- Angle D: Interaction / Conditional Filtering (evaluating signal strength conditioned on liquidity or volatility regimes).\n"
    "- Mathematical Diversity: Explore diverse mathematical structures across the batch (such as conditional triggers, statistical moments, regression residuals, or non-linear scaling) tailored to the hypothesis without forcing any named archetype or defaulting to standard price smoothing.\n"
    "- Operator Arity & Signature Guard: Strictly respect catalog bounds for all multi-argument operators (verify required lookback horizons, conditional predicates, and valid group classification fields matching operator signatures)."
)
