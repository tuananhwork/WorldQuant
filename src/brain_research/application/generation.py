"""Structured hypothesis and expression generation behind typed boundaries."""

from __future__ import annotations

import hashlib
import json
import math
import random
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from pydantic import Field

from brain_research.application.llm import OpenAICompatibleClient
from brain_research.domain.alpha import (
    EVENT_TYPE_FIELDS,
    BrainCatalog,
    ExpressionCompiler,
    default_catalog,
)
from brain_research.domain.memory import (
    AlphaPopulation,
    MemoryRetriever,
    RelevantMemoryItem,
)
from brain_research.domain.models import (
    AlphaCandidate,
    CandidateExperiment,
    ResearchPacket,
    StrictModel,
)
from brain_research.domain.portfolio import ASTDistanceCalculator
from brain_research.domain.predictive import score_candidate
from brain_research.domain.transformations import ASTGeneticEngine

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
        "densify",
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
        "divide(liabilities, assets)",
        "divide(working_capital, assets)",
        "divide(retained_earnings, assets)",
    ],
    "cashflow_profit": [
        "divide(capex, equity)",
        "divide(cashflow_op, assets)",
        "divide(ebitda, assets)",
        "divide(gross_profit, assets)",
    ],
    "efficiency_turnover": [
        "divide(inventory, equity)",
        "divide(sales, assets)",
        "divide(sales, liabilities)",
    ],
}


def generate_technical_drivers(n: int = 10, catalog: BrainCatalog | None = None) -> list[str]:
    """Generate varied technical drivers across microstructure, intraday position,
    return volatility, and trend divergence.
    """
    if catalog is None:
        return [
            f"ts_corr(close, volume, {n})",
            f"divide(volume, add(ts_mean(volume, {n}), 0.001))",
            "divide(subtract(close, low), add(subtract(high, low), 0.001))",
            "divide(subtract(open, close), add(subtract(high, low), 0.001))",
            f"divide(returns, add(ts_std_dev(returns, {n}), 0.001))",
            f"divide(subtract(close, ts_mean(close, {n})), add(ts_std_dev(close, {n}), 0.001))",
        ]
    avail_fields = catalog.field_names
    avail_ops = catalog.operator_map
    compiler = ExpressionCompiler(catalog)

    # Check if standard drivers validate
    default_drivers = [
        f"ts_corr(close, volume, {n})",
        f"divide(volume, add(ts_mean(volume, {n}), 0.001))",
        "divide(subtract(close, low), add(subtract(high, low), 0.001))",
        "divide(subtract(open, close), add(subtract(high, low), 0.001))",
        f"divide(returns, add(ts_std_dev(returns, {n}), 0.001))",
        f"divide(subtract(close, ts_mean(close, {n})), add(ts_std_dev(close, {n}), 0.001))",
    ]
    valid_defaults = [d for d in default_drivers if compiler.validate(d).valid]
    if valid_defaults:
        return valid_defaults

    # Adapt dynamically to catalog
    close_f = next((f for f in ("close", "price", "vwap") if f in avail_fields), None)
    vol_f = next((f for f in ("volume", "adv20") if f in avail_fields), None)
    ret_f = next((f for f in ("returns", close_f) if f in avail_fields), None)
    high_f = "high" if "high" in avail_fields else None
    low_f = "low" if "low" in avail_fields else None
    open_f = "open" if "open" in avail_fields else None

    drivers: list[str] = []
    if close_f and vol_f and "ts_corr" in avail_ops:
        drivers.append(f"ts_corr({close_f}, {vol_f}, {n})")
    if vol_f and "divide" in avail_ops and "add" in avail_ops and "ts_mean" in avail_ops:
        drivers.append(f"divide({vol_f}, add(ts_mean({vol_f}, {n}), 0.001))")
    if close_f and low_f and high_f and "divide" in avail_ops and "subtract" in avail_ops and "add" in avail_ops:
        drivers.append(f"divide(subtract({close_f}, {low_f}), add(subtract({high_f}, {low_f}), 0.001))")
    if open_f and close_f and low_f and high_f and "divide" in avail_ops and "subtract" in avail_ops and "add" in avail_ops:
        drivers.append(f"divide(subtract({open_f}, {close_f}), add(subtract({high_f}, {low_f}), 0.001))")
    if ret_f and "divide" in avail_ops and "add" in avail_ops and "ts_std_dev" in avail_ops:
        drivers.append(f"divide({ret_f}, add(ts_std_dev({ret_f}, {n}), 0.001))")
    if close_f and "divide" in avail_ops and "subtract" in avail_ops and "add" in avail_ops and "ts_mean" in avail_ops and "ts_std_dev" in avail_ops:
        drivers.append(f"divide(subtract({close_f}, ts_mean({close_f}, {n})), add(ts_std_dev({close_f}, {n}), 0.001))")

    if not drivers:
        for f in (ret_f, close_f, vol_f):
            if f:
                drivers.append(f)
    return drivers or [close_f or "close"]


def generate_taxonomy_expressions(catalog: BrainCatalog | None = None) -> list[str]:
    """Generate candidate expression strings alternating across all 3 fundamental taxonomy categories:
    leverage_assets, cashflow_profit, efficiency_turnover.
    Combines fundamental ratios with varied technical signals across diverse archetypes:
    multiplicative smoothing, additive dispersion, robust bounding, conditional trigger,
    mean-reversion residual, and volatility normalization.
    """
    groups = ["leverage_assets", "cashflow_profit", "efficiency_turnover"]
    decay_windows = [5, 8, 10, 15]

    if catalog is not None:
        avail_fields = catalog.field_names
        avail_ops = catalog.operator_map
        compiler = ExpressionCompiler(catalog)

        group_fields = [
            g for g in ("subindustry", "industry", "sector", "market")
            if g in avail_fields
        ] or [
            f.name for f in catalog.fields
            if getattr(f, "category", "") and str(getattr(f, "category", "")).lower() in ("group", "grouping")
        ]
        neutralizations = group_fields or ["subindustry", "industry"]

        # Catalog-derived smoothing operators
        smoothing_ops = [
            op for op in ("ts_decay_linear", "ts_mean", "ts_decay_exp_window")
            if op in avail_ops
        ]
        if not smoothing_ops:
            smoothing_ops = [
                op.name for op in catalog.operators
                if op.category and "time" in op.category.lower() and any(k in op.name for k in ("decay", "mean", "smooth"))
            ] or ["ts_decay_linear"]

        # Catalog-derived group operators
        group_neut = next((op for op in ("group_neutralize", "group_scale", "group_zscore", "group_rank") if op in avail_ops), "group_neutralize")
        group_z = next((op for op in ("group_zscore", "group_scale", "group_rank") if op in avail_ops), "group_zscore")
        group_sc = next((op for op in ("group_scale", "group_zscore", "group_rank") if op in avail_ops), "group_scale")
        group_rk = next((op for op in ("group_rank", "group_zscore", "group_scale") if op in avail_ops), "group_rank")

        # Robust bounding
        has_clip = "clip" in avail_ops
        has_win = "winsorize" in avail_ops
        def _apply_bounding(inner: str) -> str:
            if has_clip and has_win:
                return f"clip(winsorize({inner}, 3), -2.5, 2.5)"
            elif has_clip:
                return f"clip({inner}, -2.5, 2.5)"
            elif has_win:
                return f"winsorize({inner}, 3)"
            return inner

        has_cond = "if_else" in avail_ops and "greater" in avail_ops
        vol_op = next((op for op in ("ts_std_dev", "ts_zscore") if op in avail_ops), "ts_std_dev")
        has_add = "add" in avail_ops
        has_sub = "subtract" in avail_ops
        has_mul = "multiply" in avail_ops
        has_div = "divide" in avail_ops

        # Filter or construct ratios for each taxonomy group based on catalog fields
        tax_ratios: dict[str, list[str]] = {}
        for g in groups:
            valid_g_ratios = [
                r for r in FUNDAMENTAL_TAXONOMY[g]
                if compiler.validate(r).valid
            ]
            if not valid_g_ratios:
                fnd_fields = [
                    f.name for f in catalog.fields
                    if f.name in avail_fields and (
                        (getattr(f, "category", "") and "fund" in str(getattr(f, "category", "")).lower())
                        or any(m in f.name.lower() for m in ("asset", "liabilit", "sales", "equity", "ebitda", "profit", "cash"))
                    )
                ]
                base_field = next((f for f in ("assets", "equity", "sales") if f in avail_fields), None)
                if not base_field and fnd_fields:
                    base_field = fnd_fields[-1]
                if base_field and has_div:
                    valid_g_ratios = [
                        f"divide({f}, {base_field})" for f in fnd_fields if f != base_field
                    ]
                if not valid_g_ratios:
                    valid_g_ratios = fnd_fields or ["close"]
            tax_ratios[g] = valid_g_ratios

        max_len = max(len(tax_ratios[g]) for g in groups)
        tech_signals = generate_technical_drivers(10, catalog=catalog)
    else:
        neutralizations = ["subindustry", "industry"]
        tech_signals = generate_technical_drivers(10)
        tax_ratios = FUNDAMENTAL_TAXONOMY
        max_len = max(len(FUNDAMENTAL_TAXONOMY[g]) for g in groups)

    exprs: list[str] = []
    step = 0

    for i in range(max_len):
        for g in groups:
            ratios = tax_ratios[g]
            if i < len(ratios):
                ratio = ratios[i]
                for t_idx, tech_signal in enumerate(tech_signals):
                    decay = decay_windows[(step + t_idx) % len(decay_windows)]
                    neut = neutralizations[(step + t_idx) % len(neutralizations)]
                    pattern_idx = (step + t_idx) % 6
                    if catalog is None:
                        if pattern_idx == 0:
                            expr = f"ts_decay_linear(group_neutralize(multiply({ratio}, {tech_signal}), {neut}), {decay})"
                        elif pattern_idx == 1:
                            expr = f"add(group_zscore({ratio}, {neut}), group_scale({tech_signal}, {neut}))"
                        elif pattern_idx == 2:
                            expr = f"clip(winsorize(group_neutralize(subtract({ratio}, {tech_signal}), {neut}), 3), -2.5, 2.5)"
                        elif pattern_idx == 3:
                            expr = f"if_else(greater({tech_signal}, 0), group_rank({ratio}, {neut}), subtract(0, group_rank({ratio}, {neut})))"
                        elif pattern_idx == 4:
                            expr = f"ts_mean(subtract(group_rank({ratio}, {neut}), group_rank({tech_signal}, {neut})), {decay})"
                        else:
                            expr = f"group_neutralize(divide({ratio}, add(ts_std_dev({tech_signal}, {decay}), 0.001)), {neut})"
                    else:
                        s_op = smoothing_ops[(step + t_idx) % len(smoothing_ops)]
                        if pattern_idx == 0:
                            inter = f"multiply({ratio}, {tech_signal})" if has_mul else ratio
                            neut_expr = f"{group_neut}({inter}, {neut})"
                            if s_op == "ts_decay_exp_window":
                                expr = f"ts_decay_exp_window({neut_expr}, {decay}, 0.5)"
                            else:
                                expr = f"{s_op}({neut_expr}, {decay})"
                        elif pattern_idx == 1:
                            if has_add:
                                expr = f"add({group_z}({ratio}, {neut}), {group_sc}({tech_signal}, {neut}))"
                            else:
                                expr = f"{group_z}({ratio}, {neut})"
                        elif pattern_idx == 2:
                            sub_expr = f"subtract({ratio}, {tech_signal})" if has_sub else ratio
                            neut_expr = f"{group_neut}({sub_expr}, {neut})"
                            expr = _apply_bounding(neut_expr)
                        elif pattern_idx == 3:
                            if has_cond and has_sub:
                                expr = f"if_else(greater({tech_signal}, 0), {group_rk}({ratio}, {neut}), subtract(0, {group_rk}({ratio}, {neut})))"
                            else:
                                expr = f"{group_rk}({ratio}, {neut})"
                        elif pattern_idx == 4:
                            if has_sub:
                                diff = f"subtract({group_rk}({ratio}, {neut}), {group_rk}({tech_signal}, {neut}))"
                            else:
                                diff = f"{group_rk}({ratio}, {neut})"
                            if s_op == "ts_decay_exp_window":
                                expr = f"ts_decay_exp_window({diff}, {decay}, 0.5)"
                            else:
                                expr = f"{s_op}({diff}, {decay})"
                        else:
                            if has_div and has_add:
                                expr = f"{group_neut}(divide({ratio}, add({vol_op}({tech_signal}, {decay}), 0.001)), {neut})"
                            else:
                                expr = f"{group_neut}({ratio}, {neut})"

                    if expr not in exprs:
                        exprs.append(expr)
                step += 1

    if catalog is not None:
        compiler = ExpressionCompiler(catalog)
        exprs = [expr for expr in exprs if compiler.validate(expr).valid]
    return exprs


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
    import re as _re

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

    # High-frequency signals without smoothing
    raw_price_signals = any(
        p in low
        for p in ["close-open", "close - open", "open-close", "subtract(close,open)", "subtract(close, open)"]
    )
    uses_ts_delay = "ts_delay" in low

    if not has_decay:
        if raw_price_signals or uses_ts_delay:
            return "HIGH"  # Expected turnover > 0.80
        return "HIGH"  # Any unsmoothed signal is risky

    if decay_window >= 10:
        return "LOW"  # Expected turnover < 0.40
    if decay_window >= 5:
        return "MEDIUM"  # Expected turnover 0.30-0.60
    return "MEDIUM"  # Short decay windows still help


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
    def generate_paired_expressions(catalog: BrainCatalog | None = None) -> list[str]:
        if catalog is None:
            # Diverse baseline covering multiple mathematical archetypes and operator families
            return [
                # 1. Smoothing / Decay (ts_decay_linear, ts_mean, ts_decay_exp_window)
                "ts_decay_linear(group_neutralize(divide(est_eps, add(close, 0.001)), subindustry), 10)",
                "ts_mean(group_rank(multiply(est_sales, ts_rank(volume, 10)), subindustry), 15)",
                "ts_decay_exp_window(group_neutralize(multiply(sent_sentiment_score, returns), subindustry), 10, 0.5)",
                "ts_decay_linear(group_rank(divide(fnd_roe, add(assets, 0.001)), subindustry), 12)",
                "ts_mean(group_neutralize(divide(short_interest, add(adv20, 0.001)), subindustry), 10)",
                # 2. Additive / Dispersion: add(group_zscore(f1, group), group_scale(f2, group))
                "add(group_zscore(est_eps, subindustry), group_scale(returns, subindustry))",
                "add(group_zscore(fnd_roa, subindustry), group_scale(volume, subindustry))",
                "add(group_zscore(short_interest, subindustry), group_scale(vwap, subindustry))",
                "add(group_zscore(esg_score, subindustry), group_scale(adv20, subindustry))",
                "add(group_zscore(sent_buzz, subindustry), group_scale(returns, subindustry))",
                # 3. Robust Bounding: clip(winsorize(multiply(f1, f2), group), -2.5, 2.5)
                "clip(winsorize(multiply(est_sales, volume), subindustry), -2.5, 2.5)",
                "clip(winsorize(multiply(fnd_pb, returns), subindustry), -2.5, 2.5)",
                "clip(winsorize(multiply(short_interest, divide(volume, add(adv20, 0.001))), subindustry), -2.5, 2.5)",
                "clip(winsorize(multiply(esg_environmental, returns), subindustry), -2.5, 2.5)",
                "clip(winsorize(multiply(sent_sentiment_score, vwap), subindustry), -2.5, 2.5)",
                # 4. Conditional Trigger: if_else(greater(tech, 0), group_rank(fnd, group), subtract(0, group_rank(fnd, group)))
                "if_else(greater(returns, 0), group_rank(est_eps, subindustry), subtract(0, group_rank(est_eps, subindustry)))",
                "if_else(greater(subtract(close, vwap), 0), group_rank(fnd_pe, subindustry), subtract(0, group_rank(fnd_pe, subindustry)))",
                "if_else(greater(volume, adv20), group_rank(short_interest, subindustry), subtract(0, group_rank(short_interest, subindustry)))",
                "if_else(greater(returns, 0), group_rank(esg_score, subindustry), subtract(0, group_rank(esg_score, subindustry)))",
                "if_else(greater(sent_buzz, 0), group_rank(sent_sentiment_score, subindustry), subtract(0, group_rank(sent_sentiment_score, subindustry)))",
                # 5. Volatility / Ratio: divide(fnd, add(ts_std_dev(returns, 20), 0.001))
                "divide(fnd_roa, add(ts_std_dev(returns, 20), 0.001))",
                "group_neutralize(divide(est_ebitda, add(ts_std_dev(returns, 20), 0.001)), subindustry)",
                "group_rank(divide(borrow_fee, add(ts_std_dev(returns, 20), 0.001)), subindustry)",
                "group_neutralize(divide(esg_score, add(ts_std_dev(returns, 20), 0.001)), subindustry)",
                "group_rank(divide(sent_sentiment_score, add(ts_std_dev(returns, 10), 0.001)), subindustry)",
            ]

        compiler = ExpressionCompiler(catalog)
        fields = set(catalog.field_names)
        operators = set(catalog.operator_map.keys())

        group_candidates = [g for g in ("subindustry", "sector", "industry", "market") if g in fields]
        group = group_candidates[0] if group_candidates else "subindustry"

        analyst_fields = CrossDatasetPairingEngine._prioritize(
            [f for f in fields if f.startswith("est_") or "estimate" in f or "target" in f],
            ["est_eps", "est_sales", "est_ebitda", "est_net_income", "est_recommendation", "target_price"],
        )
        fnd_fields = CrossDatasetPairingEngine._prioritize(
            [
                f
                for f in fields
                if f.startswith("fnd_")
                or f
                in {
                    "ebitda",
                    "net_income",
                    "operating_income",
                    "sales",
                    "assets",
                    "equity",
                    "roe",
                    "roa",
                    "roic",
                    "pe",
                    "pb",
                }
            ],
            [
                "fnd_pe",
                "fnd_pb",
                "fnd_roe",
                "fnd_roa",
                "fnd_debt_to_equity",
                "fnd_current_ratio",
                "ebitda",
                "net_income",
                "operating_income",
            ],
        )
        micro_fields = CrossDatasetPairingEngine._prioritize(
            [f for f in fields if f in {"short_interest", "borrow_fee", "turnover_ratio", "illiquidity"}],
            ["short_interest", "borrow_fee", "turnover_ratio", "illiquidity"],
        )
        esg_fields = CrossDatasetPairingEngine._prioritize(
            [f for f in fields if f.startswith("esg")],
            ["esg_score", "esg_environmental", "esg_social", "esg_governance"],
        )
        sent_fields = CrossDatasetPairingEngine._prioritize(
            [f for f in fields if f.startswith("sent_") or "sentiment" in f or "news_" in f],
            ["sent_sentiment_score", "sent_buzz", "news_volume", "sentiment_score"],
        )
        mkt_fields = CrossDatasetPairingEngine._prioritize(
            [f for f in fields if f in {"returns", "volume", "close", "vwap", "adv20", "open", "high", "low"}],
            ["returns", "volume", "close", "vwap", "adv20"],
        )

        category_buckets = [
            ("analyst", analyst_fields),
            ("fundamental", fnd_fields),
            ("microstructure", micro_fields),
            ("esg", esg_fields),
            ("sentiment", sent_fields),
        ]

        ret_field = "returns" if "returns" in fields else (mkt_fields[0] if mkt_fields else None)
        vol_field = "volume" if "volume" in fields else (mkt_fields[0] if mkt_fields else None)
        close_field = "close" if "close" in fields else (mkt_fields[0] if mkt_fields else None)
        adv_field = "adv20" if "adv20" in fields else (mkt_fields[0] if mkt_fields else None)

        generated: list[str] = []

        # Archetype 1: Smoothing / Decay (ts_decay_linear, ts_mean, ts_decay_exp_window)
        decay_ops = [op for op in ("ts_decay_linear", "ts_mean", "ts_decay_exp_window") if op in operators]
        if decay_ops:
            for idx, (_, cat_list) in enumerate(category_buckets):
                if not cat_list:
                    continue
                f = cat_list[0]
                op = decay_ops[idx % len(decay_ops)]
                if op == "ts_decay_linear":
                    if "group_neutralize" in operators and "divide" in operators and close_field and "add" in operators:
                        expr = f"ts_decay_linear(group_neutralize(divide({f}, add({close_field}, 0.001)), {group}), 10)"
                    else:
                        expr = f"ts_decay_linear({f}, 10)"
                elif op == "ts_mean":
                    if "group_rank" in operators:
                        expr = f"ts_mean(group_rank({f}, {group}), 15)"
                    else:
                        expr = f"ts_mean({f}, 15)"
                else:  # ts_decay_exp_window
                    if "group_neutralize" in operators:
                        expr = f"ts_decay_exp_window(group_neutralize({f}, {group}), 10, 0.5)"
                    else:
                        expr = f"ts_decay_exp_window({f}, 10, 0.5)"
                generated.append(expr)

        # Archetype 2: Additive / Dispersion: add(group_zscore(f1, group), group_scale(f2, group))
        if "add" in operators and "group_zscore" in operators and "group_scale" in operators and mkt_fields:
            for idx, (_, cat_list) in enumerate(category_buckets):
                if not cat_list:
                    continue
                f1 = cat_list[min(idx, len(cat_list) - 1)]
                f2 = mkt_fields[idx % len(mkt_fields)]
                generated.append(f"add(group_zscore({f1}, {group}), group_scale({f2}, {group}))")

        # Archetype 3: Robust Bounding: clip(winsorize(multiply(f1, f2), group), -2.5, 2.5)
        if "clip" in operators and "winsorize" in operators and "multiply" in operators and mkt_fields:
            for idx, (_, cat_list) in enumerate(category_buckets):
                if not cat_list:
                    continue
                f1 = cat_list[min(idx, len(cat_list) - 1)]
                f2 = mkt_fields[(idx + 1) % len(mkt_fields)]
                generated.append(f"clip(winsorize(multiply({f1}, {f2}), {group}), -2.5, 2.5)")

        # Archetype 4: Conditional Trigger: if_else(greater(tech, 0), group_rank(fnd, group), subtract(0, group_rank(fnd, group)))
        if "if_else" in operators and "greater" in operators and "group_rank" in operators and "subtract" in operators:
            tech = ret_field or (mkt_fields[0] if mkt_fields else None)
            if tech:
                for idx, (_, cat_list) in enumerate(category_buckets):
                    if not cat_list:
                        continue
                    fnd = cat_list[0]
                    cond_expr = (
                        f"subtract({vol_field}, {adv_field})"
                        if (idx == 2 and vol_field and adv_field and "subtract" in operators)
                        else tech
                    )
                    generated.append(
                        f"if_else(greater({cond_expr}, 0), group_rank({fnd}, {group}), subtract(0, group_rank({fnd}, {group})))"
                    )

        # Archetype 5: Volatility / Ratio: divide(fnd, add(ts_std_dev(returns, 20), 0.001))
        if "divide" in operators and "ts_std_dev" in operators and "add" in operators and ret_field:
            for idx, (_, cat_list) in enumerate(category_buckets):
                if not cat_list:
                    continue
                fnd = cat_list[0]
                if idx % 2 == 0 and "group_rank" in operators:
                    generated.append(f"group_rank(divide({fnd}, add(ts_std_dev({ret_field}, 20), 0.001)), {group})")
                elif "group_neutralize" in operators:
                    generated.append(f"group_neutralize(divide({fnd}, add(ts_std_dev({ret_field}, 20), 0.001)), {group})")
                else:
                    generated.append(f"divide({fnd}, add(ts_std_dev({ret_field}, 20), 0.001))")

        valid_exprs: list[str] = []
        seen: set[str] = set()
        for expr in generated:
            if expr not in seen:
                validation = compiler.validate(expr)
                if validation.valid:
                    seen.add(expr)
                    valid_exprs.append(validation.normalized_expression)

        if not valid_exprs:
            for _, cat_list in category_buckets:
                for f in cat_list:
                    val = compiler.validate(f)
                    if val.valid:
                        valid_exprs.append(val.normalized_expression)
                        break

        return valid_exprs

CORE_PROMPT_FIELDS: tuple[str, ...] = (
    # Group fields (essential for grouping & neutralization)
    "subindustry",
    "sector",
    "industry",
    # Analyst Consensus & Estimates
    "est_eps",
    "est_sales",
    "est_ebitda",
    "est_net_income",
    "est_recommendation",
    "target_price",
    "eps_estimate",
    "recommendation_mean",
    "eps_revisions",
    # Microstructure & Short Interest
    "short_interest",
    "borrow_fee",
    "turnover_ratio",
    "illiquidity",
    # Financial Ratios & Fundamental Valuation
    "fnd_pe",
    "fnd_pb",
    "fnd_roe",
    "fnd_roa",
    "fnd_debt_to_equity",
    "fnd_current_ratio",
    "pe",
    "pb",
    "ps",
    "roe",
    "roa",
    "roic",
    "cap",
    "bookvalue",
    # Fundamental - Statements & Balance Sheet
    "sales",
    "equity",
    "capex",
    "assets",
    "liabilities",
    "cashflow_op",
    "net_income",
    "working_capital",
    "ebitda",
    "ebit",
    "eps",
    "gross_profit",
    "gross_margin",
    "operating_income",
    "debt",
    "cash",
    "fcf",
    "interest_expense",
    "inventory",
    # News Sentiment & ESG
    "sent_buzz",
    "sent_sentiment_score",
    "news_volume",
    "sentiment_score",
    "news_count",
    "esg_score",
    "esg_environmental",
    "esg_social",
    "esg_governance",
    # Price & Volume / Market Dynamics
    "close",
    "open",
    "high",
    "low",
    "volume",
    "vwap",
    "returns",
    "adv20",
    "adv60",
    "turnover",
    "sharesout",
    "market_cap",
    "beta",
    "dividend",
    "split",
    "market",
)


def _catalog_fallback_expressions(catalog: BrainCatalog, limit: int) -> list[str]:
    """Build conservative fallbacks from the active catalog, never a fixed alpha list."""
    compiler = ExpressionCompiler(catalog)
    fields = sorted(catalog.field_names)
    operators = catalog.operator_map
    candidates: list[str] = []
    field_types = {field.name: field.data_type.strip().lower() for field in catalog.fields}
    matrix_fields = [name for name in fields if field_types.get(name, "unknown") == "matrix"]
    # Prefer semantically safe smoothed candidates, while keeping the helper
    # usable with small/custom catalogs that expose only scalar fields.
    preferred_fields = matrix_fields or fields
    fundamental_markers = ("pb", "pe", "roic", "roe", "ebitda", "eps", "sales", "assets")
    preferred_fields = sorted(
        preferred_fields,
        key=lambda name: (not any(marker in name.lower() for marker in fundamental_markers), name),
    )
    # Keep the deterministic fallback batch economically diverse rather than
    # consuming the limit with only valuation fields.
    diversity_markers = ("adv", "volume", "returns", "volatility", "vwap", "std")
    preferred_fields = sorted(
        preferred_fields,
        key=lambda name: (not any(marker in name.lower() for marker in diversity_markers), name),
    )
    # Round-robin category hints ensures small fallback batches still cover
    # fundamental, earnings, market-dynamics, microstructure, and horizon dimensions.
    groups = [
        [name for name in preferred_fields if any(marker in name.lower() for marker in ("pb", "pe", "roic", "fnd_"))],
        [name for name in preferred_fields if any(marker in name.lower() for marker in ("roe", "ebitda", "eps", "est_"))],
        [name for name in preferred_fields if any(marker in name.lower() for marker in ("adv20", "volume", "returns"))],
        [name for name in preferred_fields if any(marker in name.lower() for marker in ("vwap", "turnover"))],
        [name for name in preferred_fields if any(marker in name.lower() for marker in ("close", "open", "high", "low"))],
    ]
    max_group_len = max((len(g) for g in groups), default=0)
    interleaved: list[str] = []
    for i in range(max_group_len):
        for g in groups:
            if i < len(g) and g[i] not in interleaved:
                interleaved.append(g[i])
    for f in preferred_fields:
        if f not in interleaved:
            interleaved.append(f)
    preferred_fields = interleaved

    def add(expression: str) -> None:
        if len(candidates) >= limit or expression in candidates:
            return
        validation = compiler.validate(expression)
        if validation.valid:
            candidates.append(validation.normalized_expression)

    group_candidates = [g for g in ("subindustry", "sector", "industry", "market") if g in fields]
    group_field = group_candidates[0] if group_candidates else None

    windows = (5, 20, 60)
    generators = []
    # Interleave generator families to guarantee broad category coverage in small fallback batches:
    # 1. Primary smoothing
    if "ts_decay_linear" in operators:
        generators.append(lambda f, idx: f"ts_decay_linear({f}, {windows[idx % len(windows)]})")
    # 2. Primary time series
    if "ts_zscore" in operators:
        generators.append(lambda f, idx: f"ts_zscore({f}, {windows[(idx + 2) % len(windows)]})")
    # 3. Primary group
    if group_field and "group_zscore" in operators:
        generators.append(lambda f, idx: f"group_zscore({f}, {group_field})")
    # 4. Primary cross-sectional
    if "rank" in operators:
        generators.append(lambda f, idx: f"rank({f})")
    # 5. Primary robust bounding
    if "winsorize" in operators:
        generators.append(lambda f, idx: f"winsorize({f}, 3)")
    # 6. Secondary smoothing
    if "ts_mean" in operators:
        generators.append(lambda f, idx: f"ts_mean({f}, {windows[(idx + 1) % len(windows)]})")
    # Extended smoothing
    if "ts_decay_exp_window" in operators:
        generators.append(lambda f, idx: f"ts_decay_exp_window({f}, {windows[(idx + 2) % len(windows)]}, 0.5)")
    # Extended time-series
    if "ts_rank" in operators:
        generators.append(lambda f, idx: f"ts_rank({f}, {windows[idx % len(windows)]})")
    if "ts_std_dev" in operators:
        generators.append(lambda f, idx: f"ts_std_dev({f}, {windows[(idx + 1) % len(windows)]})")
    # Extended group
    if group_field:
        if "group_rank" in operators:
            generators.append(lambda f, idx: f"group_rank({f}, {group_field})")
        if "group_scale" in operators:
            generators.append(lambda f, idx: f"group_scale({f}, {group_field})")
        if "group_neutralize" in operators:
            generators.append(lambda f, idx: f"group_neutralize({f}, {group_field})")
    # Extended cross-sectional
    if "zscore" in operators:
        generators.append(lambda f, idx: f"zscore({f})")
    if "scale" in operators:
        generators.append(lambda f, idx: f"scale({f})")
    # Extended robust bounding
    if "clip" in operators:
        generators.append(lambda f, idx: f"clip({f}, -2.5, 2.5)")

    if generators:
        for round_idx in range(len(generators)):
            for idx, field_name in enumerate(preferred_fields):
                gen_idx = (idx + round_idx) % len(generators)
                expr = generators[gen_idx](field_name, idx + round_idx)
                add(expr)
                if len(candidates) >= limit:
                    break
            if len(candidates) >= limit:
                break

    if not candidates:
        for field_name in fields:
            add(field_name)
            if len(candidates) >= limit:
                break
    return candidates


def _select_prompt_fields(
    catalog: BrainCatalog | Any,
    packet: ResearchPacket,
    topic: str | None = None,
) -> list[str]:
    """Select a rich, diverse subset of catalog fields combining multi-category sampling
    (analyst estimates, fundamental statements/ratios, short interest, news/ESG, price/volume)
    with topic clustering and packet-specific signals.
    """
    raw_field_names: Any = getattr(catalog, "field_names", set())
    if callable(raw_field_names):
        available = set(raw_field_names())
    elif isinstance(raw_field_names, (set, list, tuple, frozenset)):
        available = set(raw_field_names)
    else:
        available = set()

    if not available:
        return []

    # Map catalog fields by category if catalog.fields is populated
    catalog_fields = getattr(catalog, "fields", [])
    fields_by_category: dict[str, list[str]] = {}
    if catalog_fields:
        for field in catalog_fields:
            fname = getattr(field, "name", str(field))
            raw_cat = str(getattr(field, "category", "unknown")).upper().strip()
            # Normalize category string: replace spaces/dashes with underscores
            norm_cat = re.sub(r"[^A-Z0-9]+", "_", raw_cat).strip("_")
            if fname in available:
                fields_by_category.setdefault(norm_cat, []).append(fname)
                # Map to standard synonyms for uniform retrieval
                if "FUNDAMENTAL" in norm_cat:
                    fields_by_category.setdefault("FUNDAMENTAL", []).append(fname)
                if "ANALYST" in norm_cat:
                    fields_by_category.setdefault("ANALYST", []).append(fname)
                if "NEWS" in norm_cat or "SENTIMENT" in norm_cat:
                    fields_by_category.setdefault("NEWS", []).append(fname)
                if "PRICE" in norm_cat or "VOLUME" in norm_cat:
                    fields_by_category.setdefault("PRICE_VOLUME", []).append(fname)
                if "OPTION" in norm_cat:
                    fields_by_category.setdefault("OPTION", []).append(fname)
                if "SOCIAL" in norm_cat:
                    fields_by_category.setdefault("SOCIAL_MEDIA", []).append(fname)
                if "MODEL" in norm_cat:
                    fields_by_category.setdefault("MODEL", []).append(fname)

    candidate_topic = topic or getattr(packet, "topic", None)
    if not candidate_topic:
        text = f"{packet.hypothesis} {' '.join(c.text for c in packet.claims)}".lower()
        if any(k in text for k in ["price", "volume", "vwap", "returns"]):
            candidate_topic = "price_volume"
        elif any(
            k in text
            for k in [
                "fundamental",
                "ratio",
                "asset",
                "liability",
                "equity",
                "cash",
                "ebitda",
                "sales",
                "capex",
                "earning",
                "profit",
                "balance",
            ]
        ):
            candidate_topic = "fundamental_ratios"
        elif any(
            k in text
            for k in [
                "sentiment",
                "analyst",
                "target",
                "estimate",
                "recommendation",
                "revision",
                "consensus",
                "surprise",
            ]
        ):
            candidate_topic = "analyst_estimates"
        elif any(k in text for k in ["esg", "sustainability", "governance", "social", "environmental"]):
            candidate_topic = "esg_sustainability"
        elif any(k in text for k in ["short", "borrow", "turnover", "illiquidity", "flow"]):
            candidate_topic = "microstructure_short"
        elif any(k in text for k in ["news", "buzz"]):
            candidate_topic = "news_sentiment"
        elif any(k in text for k in ["macro", "market", "sector", "industry", "beta"]):
            candidate_topic = "macro_market"

    from brain_research.domain.catalog_data import TOPIC_CLUSTERS, get_catalog_subset

    selected_set: set[str] = set()

    def add_catalog_field(field_name: str) -> None:
        mapped = FIELD_MAPPINGS.get(field_name)
        if mapped is not None and mapped in available:
            selected_set.add(mapped)
            return
        if field_name in available:
            selected_set.add(field_name)

    # 1. Packet claims/hypothesis/formula tokens (explicitly requested/hypothesized)
    claims_text = " ".join(c.text for c in packet.claims)
    pats_text = " ".join(packet.formula_patterns)
    packet_text = f"{packet.hypothesis} {pats_text} {claims_text}"
    tokens = re.findall(r"[A-Za-z_][A-Za-z0-9_]*", packet_text)
    for token in tokens:
        token_lower = token.lower()
        mapped = FIELD_MAPPINGS.get(token_lower)
        if mapped is not None and mapped in available:
            selected_set.add(mapped)
        elif token_lower in available:
            selected_set.add(token_lower)
        elif token in available:
            selected_set.add(token)

    # 2. Group / Classification fields (essential for group neutralization and ranking)
    for grp in ("subindustry", "sector", "industry"):
        add_catalog_field(grp)

    # 3. Topic-specific cluster fields
    for field_name in get_catalog_subset(topic=candidate_topic, limit=20):
        if len(selected_set) >= 60:
            break
        add_catalog_field(field_name)

    # 4. Stratified category sampling from active catalog (guarantees diverse representation)
    if fields_by_category:
        category_sample_order = [
            "PRICE_VOLUME",
            "ANALYST",
            "FUNDAMENTAL",
            "NEWS",
            "OPTION",
            "SOCIAL_MEDIA",
            "MODEL",
        ]
        # Seed pseudo-random sampling with packet identifier for deterministic yet broad space exploration
        seed_str = f"{getattr(packet, 'packet_id', '')}:{packet.hypothesis}"
        rng = random.Random(int(hashlib.md5(seed_str.encode()).hexdigest(), 16))

        # First pass: Sample 6 distinct fields per category
        for cat in category_sample_order:
            c_list = list(dict.fromkeys(fields_by_category.get(cat, [])))
            if c_list:
                sampled = rng.sample(c_list, min(6, len(c_list))) if len(c_list) > 6 else c_list
                for fname in sampled:
                    if len(selected_set) >= 60:
                        break
                    add_catalog_field(fname)

        # Second pass: Fill remaining capacity up to 64
        for cat in category_sample_order:
            c_list = list(dict.fromkeys(fields_by_category.get(cat, [])))
            if c_list:
                for fname in rng.sample(c_list, min(10, len(c_list))):
                    if len(selected_set) >= 64:
                        break
                    add_catalog_field(fname)

    # 5. Fallback multi-category sampling via TOPIC_CLUSTERS
    for cat_name in (
        "price_volume",
        "analyst_estimates",
        "microstructure_short",
        "financial_ratios",
        "fundamental_basic",
        "esg_sustainability",
        "news_sentiment",
    ):
        for field_name in TOPIC_CLUSTERS.get(cat_name, []):
            if len(selected_set) >= 64:
                break
            add_catalog_field(field_name)

    # 6. Core prompt fields
    for f in CORE_PROMPT_FIELDS:
        if len(selected_set) >= 64:
            break
        add_catalog_field(f)

    if not selected_set:
        return sorted(available)[:64]

    return sorted(selected_set)[:64]


def _format_prompt_fields(catalog: BrainCatalog | Any, field_names: list[str]) -> str:
    """Format only selected catalog fields with bounded, deterministic rich metadata."""
    fields_list = getattr(catalog, "fields", [])
    by_name = {getattr(field, "name", str(field)): field for field in fields_list} if fields_list else {}
    formatted: list[str] = []
    for name in sorted(set(field_names)):
        field = by_name.get(name)
        if field is not None:
            raw_desc = getattr(field, "description", "")
            description = str(raw_desc).strip()[:256] if raw_desc else "unknown"
            raw_cat = getattr(field, "category", "")
            category = str(raw_cat).strip()[:128] if raw_cat else "unknown"
            raw_type = getattr(field, "data_type", "")
            data_type = str(raw_type).strip()[:128] if raw_type else "unknown"
            rec_ops = getattr(field, "recommended_operators", []) or []
            operators = ",".join(sorted({str(op).strip()[:64] for op in rec_ops if str(op).strip()})) or "unknown"
            formatted.append(f"{name} [category={category}, type={data_type}, description={description}, operators={operators}]")
        else:
            formatted.append(f"{name} [category=unknown, type=unknown, description=unknown, operators=unknown]")
    return "; ".join(formatted)


def _extract_experiment_details(exp: Any) -> tuple[str, Any, Any, list[str]]:
    """Extract expression, simulation, evaluation, and rejection reasons safely."""
    if isinstance(exp, dict):
        cand = exp.get("candidate", {})
        if isinstance(cand, dict):
            expr = cand.get("expression", "")
        else:
            expr = getattr(cand, "expression", str(exp.get("expression", "")))
        sim = exp.get("simulation")
        eval_dec = exp.get("evaluation")
        reasons = list(exp.get("rejection_reasons", []))
    else:
        cand = getattr(exp, "candidate", None) or getattr(exp, "alpha", None)
        if cand is not None:
            expr = getattr(cand, "expression", str(cand))
        else:
            expr = getattr(exp, "expression", str(exp))
        sim = getattr(exp, "simulation", None) or getattr(
            exp, "simulation_result", None
        )
        eval_dec = getattr(exp, "evaluation", None)
        reasons = list(getattr(exp, "rejection_reasons", []) or [])

    if not reasons and eval_dec is not None:
        reasons = list(getattr(eval_dec, "rejection_reasons", []) or [])

    return expr, sim, eval_dec, reasons


def _build_correlation_feedback(
    known_correlations: list[dict[str, Any]] | list[Any] | Any | None,
) -> str:
    """Format known self-correlated alpha expressions from ResearchMemory (or list of dicts) into prompt warnings
    and inject negative constraints."""
    if known_correlations is None:
        return ""
    if isinstance(known_correlations, list):
        known_corrs = known_correlations
    else:
        known_corrs = getattr(known_correlations, "known_correlations", [])

    is_feedback_obj = hasattr(known_correlations, "detected_toxic_denominators") or hasattr(
        known_correlations, "failed_check"
    )

    if not known_corrs and not is_feedback_obj:
        return ""

    lines: list[str] = [
        "Known High Self-Correlation Directives (Server Feedback):",
        "The following factor themes and expressions exhibited high self-correlation on the WQB server:",
    ]

    records: list[tuple[str, str | None, float | None]] = []
    for rec in known_corrs:
        if isinstance(rec, dict):
            expr = rec.get("expression") or rec.get("alpha_id", "")
            corr_id = rec.get("correlated_alpha_id") or rec.get("target_alpha_id")
            max_corr = rec.get("max_correlation") or rec.get("correlation")
        else:
            expr = getattr(rec, "expression", str(rec))
            corr_id = getattr(rec, "correlated_alpha_id", None) or getattr(
                rec, "target_alpha_id", None
            )
            max_corr = getattr(rec, "max_correlation", None) or getattr(
                rec, "correlation", None
            )
        if expr:
            records.append(
                (
                    str(expr),
                    str(corr_id) if corr_id else None,
                    float(max_corr) if max_corr is not None else None,
                )
            )

    all_expr_str = " ".join(r[0] for r in records)

    # Extract abstract factor themes
    themes: list[str] = []
    expr_lower = all_expr_str.lower()
    if any(k in expr_lower for k in ("close", "open", "high", "low", "returns", "vwap")):
        themes.append("Price momentum / reversal")
    if any(k in expr_lower for k in ("volume", "adv20", "turnover", "sharesout")):
        themes.append("Volume & liquidity dynamics")
    if any(k in expr_lower for k in ("pe", "pb", "roe", "roa", "assets", "equity", "sales", "ebitda", "operating_income")):
        themes.append("Fundamental valuation & financial ratios")
    if any(k in expr_lower for k in ("est_", "estimate")):
        themes.append("Analyst estimates & revisions")
    if any(k in expr_lower for k in ("sent_", "news_")):
        themes.append("Sentiment & news buzz")
    if any(k in expr_lower for k in ("short_", "borrow_")):
        themes.append("Short interest & microstructure")
    if themes:
        lines.append(f"- Saturated factor themes identified: {', '.join(themes)}")

    # Extract saturated / toxic denominator tokens
    detected_toxic = list(getattr(known_correlations, "detected_toxic_denominators", []))
    denom_matches = re.findall(r"divide\s*\([^,]+,\s*(?:add\s*\()?([a-zA-Z_][a-zA-Z0-9_]*)", all_expr_str)
    combined_denoms = sorted(set(detected_toxic + [d for d in denom_matches if d in {"cap", "adv20", "close", "sharesout"}]))
    if combined_denoms:
        lines.append(f"- Saturated denominator tokens to avoid: {', '.join(combined_denoms)}")

    # Cap raw examples to at most 2-3 to avoid priming / prompt saturation
    max_raw_examples = 3
    for expr, corr_id, max_corr in records[:max_raw_examples]:
        corr_str = (
            f" (correlated with {corr_id or 'WQB Alpha'}, r={max_corr:.4f})"
            if max_corr is not None
            else (f" (correlated with {corr_id})" if corr_id else "")
        )
        lines.append(f"- AVOID expressions structurally similar to: '{expr}'{corr_str}")

    if len(records) > max_raw_examples:
        remaining = len(records) - max_raw_examples
        lines.append(
            f"- Note: {remaining} additional correlated expressions summarized above to prevent prompt saturation."
        )

    lines.append(
        "CRITICAL DIRECTIVE: DO NOT generate expressions with identical or near-identical "
        "signal structures to the high self-correlation alphas listed above."
    )
    lines.append("NEGATIVE CONSTRAINTS & DECORRELATION RULES:")
    lines.append(
        "CRITICAL CONSTRAINT: Do NOT divide fundamental features by market cap ('cap'). "
        "Using 'cap' as denominator correlates strongly (>0.70) with active OS portfolio alphas (based on observed server feedback)."
    )
    lines.append(
        "Explore alternative scaling metrics (such as 'equity', 'assets', or 'liabilities') "
        "and distribution moments rather than relying on saturated denominators."
    )
    lines.append(
        "Encourage orthogonal operator combinations (such as cross-sectional dispersion, "
        "conditional triggers, or volatility normalization) rather than purely homogeneous formula structures."
    )
    return "\n".join(lines)


def _build_cartography_feedback(
    cartography: Any | None,
    known_correlations: list[dict[str, Any]] | list[Any] | Any | None = None,
) -> str:
    """Build diversity guidelines from factor space cartography and known correlations."""
    if cartography is None and not known_correlations:
        return ""

    lines: list[str] = []
    if cartography is not None:
        lines.append("Cartography & Diversity Directives:")
        theme_counts = getattr(cartography, "theme_experiment_counts", {})
        if isinstance(theme_counts, dict) and theme_counts:
            high_fail_themes = []
            for theme, count in theme_counts.items():
                fail_rate = (
                    cartography.get_failure_rate(theme)
                    if hasattr(cartography, "get_failure_rate")
                    else 0.0
                )
                if fail_rate >= 0.60 and count >= 2:
                    high_fail_themes.append(str(theme))
            if high_fail_themes:
                lines.append(
                    f"- Highly saturated themes with high failure rates (AVOID over-using): "
                    f"{', '.join(high_fail_themes)}"
                )
        explored_fields = getattr(cartography, "explored_field_tokens", [])
        if isinstance(explored_fields, list) and explored_fields:
            lines.append(
                f"- Explored fields so far: {', '.join([str(f) for f in explored_fields[:8]])}"
            )
        lines.append(
            "- Prioritize orthogonal signals combining fundamental multiples, volume dynamics, "
            "or volatility normalization."
        )

    corr_data = known_correlations
    if corr_data is None and hasattr(cartography, "known_correlations"):
        corr_data = getattr(cartography, "known_correlations", None)
    if corr_data is None and hasattr(cartography, "memory"):
        corr_data = getattr(getattr(cartography, "memory"), "known_correlations", None)

    if corr_data:
        corr_feedback = _build_correlation_feedback(corr_data)
        if corr_feedback:
            lines.append(corr_feedback)

    return "\n".join(lines)


def _build_prior_feedback(
    prior_experiments: list[CandidateExperiment] | list[Any] | None = None,
    *,
    relevant_items: list[RelevantMemoryItem] | None = None,
    current_hypothesis: str | None = None,
    target_fields: list[str] | None = None,
    theme: str | None = None,
    memory: Any | None = None,
    catalog_version: str | None = None,
    settings: dict[str, str] | None = None,
    regime: str | None = None,
) -> str:
    """Format contextually relevant and historical simulation results into actionable feedback."""
    items_to_format: list[RelevantMemoryItem] = []

    if relevant_items is not None and len(relevant_items) > 0:
        items_to_format = list(relevant_items)
    elif memory is not None and hasattr(memory, "query_relevant_feedback"):
        try:
            items_to_format = memory.query_relevant_feedback(
                current_hypothesis=current_hypothesis or "",
                target_fields=target_fields or [],
                theme=theme or "",
                top_k=5,
                catalog_version=catalog_version,
                settings=settings,
                regime=regime,
            )
        except Exception:
            items_to_format = []

    if not items_to_format and prior_experiments:
        if current_hypothesis or target_fields or theme or len(prior_experiments) > 4:
            try:
                retriever = MemoryRetriever(experiments=prior_experiments)
                items_to_format = retriever.query_relevant_feedback(
                    current_hypothesis=current_hypothesis or "",
                    target_fields=target_fields or [],
                    theme=theme or "",
                    top_k=5,
                )
            except Exception:
                items_to_format = []

    lines: list[str] = [
        "Prior Simulation Results & Metric Feedback:",
        "Relevant Historical Experiments for this Signal Theme:",
    ]

    count = 0
    if items_to_format:
        for item in items_to_format:
            count += 1
            expr = item.expression
            sharpe = item.sharpe
            turnover = item.turnover
            fitness = item.fitness
            reasons = item.rejection_reasons
            reasons_str = ", ".join(reasons) or "None"
            reasons_upper = [r.upper() for r in reasons]
            reasons_combined = " ".join(reasons_upper)

            if item.is_positive:
                lines.append(f"- [PASSED - Sharpe {sharpe:.2f}]: '{expr}'")
                lines.append(
                    f"- Alpha: '{expr}' | Sharpe: {sharpe:.2f} | "
                    f"Turnover: {turnover:.2f} | Fitness: {fitness:.2f} | "
                    f"Rejections: None"
                )
                lines.append(
                    "  => Positive Pattern: Preserve the underlying economic hypothesis while exploring orthogonal mathematical formulations, alternate operator families, and diverse time horizons."
                )
            else:
                if item.sim_status == "FAILED" or item.error_code:
                    reason = item.error_code or (
                        reasons[0] if reasons else "Simulation error on backend"
                    )
                    lines.append(
                        f"- [FAILED - {reason}]: '{expr}' -> Reason: {reason}. Fix: Avoid invalid operator usage or event-type arguments."
                    )
                    lines.append(f"- Alpha: '{expr}' | Status: FAILED | Reason: {reason}")
                    lines.append(
                        "  => Lesson: Avoid invalid operator usage or event-type arguments."
                    )
                elif (
                    turnover > 0.70
                    or "HIGH_TURNOVER" in reasons_combined
                    or "TURNOVER" in reasons_combined
                ):
                    lines.append(
                        f"- [FAILED - High Turnover ({turnover:.2f})]: '{expr}' -> "
                        "Reason: Turnover exceeded the policy limit. Fix: reduce trading churn "
                        "or sensitivity using available Time Series smoothing or regime-filtering options in context."
                    )
                    lines.append(
                        f"- Alpha: '{expr}' | Sharpe: {sharpe:.2f} | "
                        f"Turnover: {turnover:.2f} | Fitness: {fitness:.2f} | "
                        f"Rejections: {reasons_str}"
                    )
                    lines.append(
                        f"  => Biểu thức '{expr}' đạt Sharpe={sharpe:.2f} nhưng bị vi phạm Turnover={turnover:.2f}. "
                        "Hãy đề xuất các phương án catalog-valid làm giảm turnover và kiểm chứng độc lập qua simulation."
                    )
                elif (
                    "CONCENTRATED_WEIGHT" in reasons_combined
                    or "SUB_UNIVERSE" in reasons_combined
                    or "VARIANCE" in reasons_combined
                ):
                    lines.append(
                        f"- [FAILED - Concentrated Weight]: '{expr}' -> "
                        "Reason: Concentrated weight exceeded the policy limit. Fix: reduce exposure concentration "
                        "or cross-sectional sensitivity using available Group, Cross Sectional, or Transformational options in context."
                    )
                    lines.append(
                        f"- Alpha: '{expr}' | Sharpe: {sharpe:.2f} | "
                        f"Turnover: {turnover:.2f} | Fitness: {fitness:.2f} | "
                        f"Rejections: {reasons_str}"
                    )
                    lines.append(
                        f"  => Biểu thức '{expr}' bị vi phạm CONCENTRATED_WEIGHT. "
                        "Hãy đề xuất các phương án catalog-valid làm giảm concentration và kiểm chứng độc lập qua simulation."
                    )
                elif sharpe < 1.25 or "LOW_SHARPE" in reasons_combined:
                    lines.append(
                        f"- [FAILED - Low Sharpe ({sharpe:.2f})]: '{expr}' -> "
                        "Reason: Sharpe below the policy threshold. Fix: propose independent alternative hypotheses "
                        "and explore diverse operator categories available in context."
                    )
                    lines.append(
                        f"- Alpha: '{expr}' | Sharpe: {sharpe:.2f} | "
                        f"Turnover: {turnover:.2f} | Fitness: {fitness:.2f} | "
                        f"Rejections: {reasons_str}"
                    )
                    lines.append(
                        f"  => Biểu thức '{expr}' có Sharpe={sharpe:.2f} < 1.25. "
                        "Hãy đề xuất các giả thiết độc lập và biểu thức hợp lệ khác biệt về cấu trúc."
                    )
                elif fitness < 1.0:
                    lines.append(
                        f"- [FAILED - Low Fitness ({fitness:.2f})]: '{expr}' -> "
                        "Reason: Fitness below the policy threshold. Fix: explore alternative catalog field categories "
                        "(e.g. fundamental or ratio domains) and normalization options available in context."
                    )
                    lines.append(
                        f"- Alpha: '{expr}' | Sharpe: {sharpe:.2f} | "
                        f"Turnover: {turnover:.2f} | Fitness: {fitness:.2f} | "
                        f"Rejections: {reasons_str}"
                    )
                    lines.append(
                        "  => Low Fitness despite good Sharpe: Signal is likely overcrowded. "
                        "Explore an independent hypothesis using catalog-valid fields and structurally distinct transformations."
                    )
                elif reasons:
                    reason = reasons[0]
                    lines.append(
                        f"- [FAILED - {reason}]: '{expr}' -> Reason: {reason}. Fix: Check syntax and valid field/operator usage."
                    )
                    lines.append(
                        f"- Alpha: '{expr}' | Status: FAILED | Reason: {reason}"
                    )
                    lines.append(
                        "  => Lesson: Check syntax and valid field/operator usage."
                    )
                else:
                    lines.append(
                        f"- [FAILED]: '{expr}' -> Reason: Unverified simulation."
                    )
                    lines.append(
                        f"- Alpha: '{expr}' | Status: FAILED | "
                        "Reason: Experiment unverified or failed static validation"
                    )
                    lines.append(
                        "  => Lesson: Check syntax and valid field/operator usage."
                    )
    elif prior_experiments:
        for exp in reversed(prior_experiments):
            if count >= 4:
                break
            expr, sim, eval_dec, reasons = _extract_experiment_details(exp)
            if not expr:
                continue
            count += 1
            sim_status = None
            if sim is not None:
                status_val = getattr(sim, "status", None)
                sim_status = (
                    getattr(status_val, "value", str(status_val))
                    if status_val is not None
                    else None
                )

            if sim_status == "FAILED":
                error_code = getattr(sim, "error_code", None)
                reason = error_code or (
                    reasons[0] if reasons else "Simulation error on backend"
                )
                lines.append(
                    f"- [FAILED - {reason}]: '{expr}' -> Reason: {reason}. Fix: Avoid invalid operator usage."
                )
                lines.append(
                    f"- Alpha: '{expr}' | Status: FAILED | Reason: {reason}"
                )
                lines.append(
                    "  => Lesson: Avoid invalid operator usage or event-type arguments."
                )
            elif sim_status == "SUCCEEDED":
                metrics = getattr(sim, "metrics", {}) or {}
                sharpe = metrics.get("sharpe", 0.0)
                turnover = metrics.get("turnover", 0.0)
                fitness = metrics.get("fitness", 0.0)
                reasons_str = ", ".join(reasons) or "None"

                checks = getattr(sim, "checks", []) or []
                failed_checks = [
                    str(c.get("name"))
                    for c in checks
                    if isinstance(c, dict)
                    and c.get("result") == "FAIL"
                    and c.get("name") is not None
                ]
                checks_str = (
                    f" | Failed Checks: {', '.join(failed_checks)}"
                    if failed_checks
                    else ""
                )

                reasons_upper = [r.upper() for r in reasons] + [
                    str(fc).upper() for fc in failed_checks
                ]
                reasons_combined = " ".join(reasons_upper)

                if (
                    turnover > 0.70
                    or "HIGH_TURNOVER" in reasons_combined
                    or "TURNOVER" in reasons_combined
                ):
                    lines.append(
                        f"- [FAILED - High Turnover ({turnover:.2f})]: '{expr}' -> "
                        "Reason: Turnover exceeded the policy limit. Fix: reduce trading churn "
                        "or sensitivity using available Time Series smoothing or regime-filtering options in context."
                    )
                    lines.append(
                        f"- Alpha: '{expr}' | Sharpe: {sharpe:.2f} | "
                        f"Turnover: {turnover:.2f} | Fitness: {fitness:.2f} | "
                        f"Rejections: {reasons_str}{checks_str}"
                    )
                    lines.append(
                        f"  => Biểu thức '{expr}' đạt Sharpe={sharpe:.2f} nhưng bị vi phạm Turnover={turnover:.2f}. "
                        "Hãy đề xuất các phương án catalog-valid làm giảm turnover và kiểm chứng độc lập qua simulation."
                    )
                elif (
                    "CONCENTRATED_WEIGHT" in reasons_combined
                    or "SUB_UNIVERSE" in reasons_combined
                    or "VARIANCE" in reasons_combined
                ):
                    lines.append(
                        f"- [FAILED - Concentrated Weight]: '{expr}' -> "
                        "Reason: Concentrated weight exceeded the policy limit. Fix: reduce exposure concentration "
                        "or cross-sectional sensitivity using available Group, Cross Sectional, or Transformational options in context."
                    )
                    lines.append(
                        f"- Alpha: '{expr}' | Sharpe: {sharpe:.2f} | "
                        f"Turnover: {turnover:.2f} | Fitness: {fitness:.2f} | "
                        f"Rejections: {reasons_str}{checks_str}"
                    )
                    lines.append(
                        f"  => Biểu thức '{expr}' bị vi phạm CONCENTRATED_WEIGHT. "
                        "Hãy đề xuất các phương án catalog-valid làm giảm concentration và kiểm chứng độc lập qua simulation."
                    )
                elif sharpe < 1.25 or "LOW_SHARPE" in reasons_combined:
                    lines.append(
                        f"- [FAILED - Low Sharpe ({sharpe:.2f})]: '{expr}' -> "
                        "Reason: Sharpe below the policy threshold. Fix: propose independent alternative hypotheses "
                        "and explore diverse operator categories available in context."
                    )
                    lines.append(
                        f"- Alpha: '{expr}' | Sharpe: {sharpe:.2f} | "
                        f"Turnover: {turnover:.2f} | Fitness: {fitness:.2f} | "
                        f"Rejections: {reasons_str}{checks_str}"
                    )
                    lines.append(
                        f"  => Biểu thức '{expr}' có Sharpe={sharpe:.2f} < 1.25. "
                        "Hãy đề xuất các giả thiết độc lập và biểu thức hợp lệ khác biệt về cấu trúc."
                    )
                elif fitness < 1.0:
                    lines.append(
                        f"- [FAILED - Low Fitness ({fitness:.2f})]: '{expr}' -> "
                        "Reason: Fitness below the policy threshold. Fix: explore alternative catalog field categories "
                        "(e.g. fundamental or ratio domains) and normalization options available in context."
                    )
                    lines.append(
                        f"- Alpha: '{expr}' | Sharpe: {sharpe:.2f} | "
                        f"Turnover: {turnover:.2f} | Fitness: {fitness:.2f} | "
                        f"Rejections: {reasons_str}{checks_str}"
                    )
                    lines.append(
                        "  => Low Fitness despite good Sharpe: Signal is likely overcrowded. "
                        "Explore an independent hypothesis using catalog-valid fields and structurally distinct transformations."
                    )
                else:
                    lines.append(f"- [PASSED - Sharpe {sharpe:.2f}]: '{expr}'")
                    lines.append(
                        f"- Alpha: '{expr}' | Sharpe: {sharpe:.2f} | "
                        f"Turnover: {turnover:.2f} | Fitness: {fitness:.2f} | "
                        f"Rejections: {reasons_str}{checks_str}"
                    )
                    lines.append(
                        "  => Positive Pattern: Preserve the underlying economic hypothesis while exploring orthogonal mathematical formulations, alternate operator families, and diverse time horizons."
                    )
            elif reasons:
                reason = reasons[0]
                lines.append(
                    f"- [FAILED - {reason}]: '{expr}' -> Reason: {reason}. Fix: Check syntax and valid field/operator usage."
                )
                lines.append(
                    f"- Alpha: '{expr}' | Status: FAILED | Reason: {reason}"
                )
                lines.append(
                    "  => Lesson: Check syntax and valid field/operator usage."
                )
            else:
                lines.append(
                    f"- [FAILED]: '{expr}' -> Reason: Unverified simulation."
                )
                lines.append(
                    f"- Alpha: '{expr}' | Status: FAILED | "
                    "Reason: Experiment unverified or failed static validation"
                )
                lines.append(
                    "  => Lesson: Check syntax and valid field/operator usage."
                )

    if count == 0:
        return ""

    lines.append(
        "Directives: Learn from prior feedback above. "
        "Aim for Sharpe > 1.25, Fitness > 1.0, and Turnover < 0.30-0.40."
    )
    return "\n".join(lines)


class GeneratedAlphaBatch(StrictModel):
    """The only LLM shape accepted by the alpha generation node."""

    hypothesis: str = Field(min_length=1, max_length=8_192)
    expressions: list[str] = Field(min_length=1, max_length=32)
    rationale: list[str] = Field(default_factory=list, max_length=32)


class GenerationResult(StrictModel):
    """Compiled candidates plus model/prompt lineage."""

    prompt_version: str
    prompt_hash: str = Field(min_length=64, max_length=64)
    model_name: str
    generated_at: datetime
    candidates: list[AlphaCandidate] = Field(default_factory=list)
    rejected_expressions: list[str] = Field(default_factory=list)
    usage: dict[str, float] = Field(default_factory=dict)


def _select_diverse_expressions(expressions: list[str], limit: int) -> list[str]:
    """Select valid expressions using quality-neutral novelty rather than keyword bias."""
    if limit <= 0:
        return []
    remaining = list(dict.fromkeys(expressions))
    selected: list[str] = []
    token_sets = {expr: set(re.findall(r"[A-Za-z_][A-Za-z0-9_]*", expr.lower())) for expr in remaining}
    while remaining and len(selected) < limit:
        if not selected:
            chosen = remaining[0]
        else:
            chosen = max(remaining, key=lambda expr: min(
                1.0 - (len(token_sets[expr] & token_sets[other]) / max(1, len(token_sets[expr] | token_sets[other])))
                for other in selected
            ))
        selected.append(chosen)
        remaining.remove(chosen)
    return selected


class AlphaGenerator:
    """Ask the LLM for ideas, then make the local compiler the source of truth."""

    def __init__(
        self,
        *,
        client: OpenAICompatibleClient,
        catalog: BrainCatalog,
        prompt_version: str = "alpha-generation-v2",
        max_candidates: int = 8,
        temperature: float = 0.6,
    ) -> None:
        self.client = client
        self.compiler = ExpressionCompiler(catalog)
        self.prompt_version = prompt_version
        self.max_candidates = max(1, min(max_candidates, 32))
        self.temperature = max(0.0, min(float(temperature), 1.5))

    def generate(
        self,
        packet: ResearchPacket,
        *,
        prior_experiments: list[CandidateExperiment] | None = None,
        cartography: Any | None = None,
        known_correlations: list[dict[str, Any]] | list[Any] | Any | None = None,
        memory: Any | None = None,
        topic: str | None = None,
        regime: str | None = None,
    ) -> GenerationResult:
        context = "\n".join(
            f"[{claim.claim_id}] {claim.text} (sources: {', '.join(claim.source_ids)})"
            for claim in packet.claims
        )
        prompt_fields = _select_prompt_fields(
            self.compiler.catalog, packet, topic=topic
        )
        current_hyp = packet.hypothesis or (
            packet.claims[0].text if packet.claims else ""
        )
        theme_inferred = topic
        if not theme_inferred and cartography is not None and hasattr(cartography, "infer_theme"):
            theme_inferred = str(cartography.infer_theme(" ".join(prompt_fields)))

        feedback_section = _build_prior_feedback(
            prior_experiments,
            current_hypothesis=current_hyp,
            target_fields=prompt_fields,
            theme=theme_inferred,
            memory=memory,
            catalog_version=self.compiler.catalog.catalog_version,
            settings=self.compiler.catalog.settings,
            regime=regime,
        )

        corr_data = known_correlations
        if corr_data is None and memory is not None:
            corr_data = getattr(memory, "known_correlations", None)
        if corr_data is None and hasattr(cartography, "known_correlations"):
            corr_data = getattr(cartography, "known_correlations", None)
        if corr_data is None and hasattr(cartography, "memory"):
            corr_data = getattr(
                getattr(cartography, "memory"), "known_correlations", None
            )

        cartography_section = _build_cartography_feedback(
            cartography, known_correlations=corr_data
        )
        correlation_section = _build_correlation_feedback(corr_data)

        # Extract catalog metadata dynamically
        cat_op_categories = sorted(
            {op.category for op in self.compiler.catalog.operators if op.category}
        )
        cat_field_categories = sorted(
            {f.category for f in self.compiler.catalog.fields if f.category}
        )
        dynamic_event_fields = sorted(
            f.name for f in self.compiler.catalog.fields if getattr(f, "is_event", False)
        ) or sorted(EVENT_TYPE_FIELDS & self.compiler.catalog.field_names) or sorted(EVENT_TYPE_FIELDS)

        catalog_meta_parts: list[str] = []
        if cat_op_categories:
            catalog_meta_parts.append(
                f"- Available Operator Categories: {', '.join(cat_op_categories)}"
            )
        if cat_field_categories:
            catalog_meta_parts.append(
                f"- Available Field Categories: {', '.join(cat_field_categories)}"
            )
        catalog_meta_section = "\n".join(catalog_meta_parts)
        if catalog_meta_section:
            catalog_meta_section = f"\n\nCATALOG METADATA:\n{catalog_meta_section}"

        system_prompt = (
            "You are a WorldQuant BRAIN quantitative alpha researcher generating "
            "FASTEXPR expressions. Return only the requested JSON schema matching GeneratedAlphaBatch "
            "(keys: 'hypothesis' and 'expressions').\n"
            "Use only catalog-resolved fields and operators explicitly provided in the allowed lists.\n"
            "Optimize against the evaluation policy and research objective; do not assume fixed metric thresholds."
            f"{catalog_meta_section}\n\n"
            "FASTEXPR SYNTAX AND SCHEMA CONSTRAINTS:\n"
            f"- Return 1 to {self.max_candidates} valid, distinct FASTEXPR expressions.\n"
            "- Each operator call must satisfy its catalog argument count bounds.\n"
            "- Group operators require a valid group classification field matching operator signature.\n"
            "- Time-series operators require an integer lookback window matching signal horizon and frequency.\n"
            "- Never invent citations, credentials, or submit actions.\n\n"
            "DYNAMIC SAFETY AND HYGIENE CONSTRAINTS:\n"
            "- DO NOT use close-open as the SOLE primary signal.\n"
            "- DO NOT nest identical ranking or scaling operators more than 2 times.\n"
            "- Avoid unsupported or unjustified operator nesting; let simulation feedback determine smoothing.\n"
            f"- DO NOT use event-type fields ({', '.join(dynamic_event_fields)}) inside time-series operators.\n"
            "- Apply time-series smoothing matching signal horizon to maintain turnover within platform limits without diluting signal efficacy.\n\n"
            "EXPLORATION AND DIVERSITY GUIDANCE:\n"
            "Explore varied mathematical formulations and cross-category field combinations supported by catalog metadata. "
            "Ensure each candidate expression has a distinct mathematical formulation and economic rationale across the batch."
        )
        if correlation_section:
            system_prompt += f"\n\n{correlation_section}"

        user_prompt_parts = [
            f"Prompt version: {self.prompt_version}",
            f"Research hypothesis: {packet.hypothesis}",
            f"Allowed fields: {_format_prompt_fields(self.compiler.catalog, prompt_fields)}",
            (
                f"Allowed operators: "
                f"{', '.join(sorted(self.compiler.catalog.operator_map))}"
            ),
            (
                f"Formula patterns extracted from cited sources: "
                f"{', '.join(packet.formula_patterns) or 'none'}"
            ),
            f"Cited claims:\n{context}",
        ]
        if feedback_section:
            user_prompt_parts.append(feedback_section)
        if cartography_section:
            user_prompt_parts.append(cartography_section)

        user_prompt_parts.append(
            f"Produce a concise, testable hypothesis and 1 to {self.max_candidates} distinct expressions. "
            "Vary the mathematical formulation across the batch to cover different economic intuitions "
            "(e.g., Reversal/Mean-reversion, Analyst Estimates/Surprises, Fundamental Quality/Efficiency, "
            "Liquidity/Flow Imbalance, Multi-Factor Z-Scores). "
            "Use only Allowed fields/operators and ensure every expression is syntactically valid FASTEXPR. "
            "The expressions array must not be empty."
        )

        user_prompt = "\n\n".join(user_prompt_parts)

        prompt_hash = hashlib.sha256(
            json.dumps(
                {"system": system_prompt, "user": user_prompt},
                sort_keys=True,
                separators=(",", ":"),
            ).encode()
        ).hexdigest()

        response = self.client.complete_json(
            system=system_prompt,
            user=user_prompt,
            response_model=GeneratedAlphaBatch,
            temperature=self.temperature,
        )

        candidates: list[AlphaCandidate] = []
        rejected: list[str] = []
        seen: set[str] = set()
        raw_expressions = [
            *packet.formula_patterns,
            *response.expressions,
        ]

        # Derive catalog operator families/categories
        catalog_op_families: dict[str, set[str]] = {}
        for op in self.compiler.catalog.operators:
            cat_key = (op.category or "").lower().replace(" ", "_")
            if cat_key:
                catalog_op_families.setdefault(cat_key, set()).add(op.name.lower())
        for fam, ops in OPERATOR_FAMILIES.items():
            s = catalog_op_families.setdefault(fam, set())
            s.update(op.lower() for op in ops if op in self.compiler.catalog.operator_map)

        # Derive catalog field categories
        catalog_field_categories: dict[str, set[str]] = {}
        for f in self.compiler.catalog.fields:
            if f.category:
                catalog_field_categories.setdefault(f.category, set()).add(f.name.lower())

        def _expression_priority(expr: str) -> int:
            score = 0
            low = expr.lower()
            norm_expr = re.sub(r"\s+", "", low)
            if any(
                norm_expr == re.sub(r"\s+", "", pat.lower())
                for pat in packet.formula_patterns
            ):
                score += 100
            tokens = set(re.findall(r"\b[a-z_][a-z0-9_]*\b", low))

            # 1. Catalog-derived operator family/category coverage & entropy
            family_counts: dict[str, int] = {}
            for fam, ops in catalog_op_families.items():
                cnt = sum(1 for op in ops if op in tokens)
                if cnt > 0:
                    family_counts[fam] = cnt

            # Operator Family Coverage bonus (+5 per distinct family represented)
            family_coverage = len(family_counts)
            score += family_coverage * 5

            # Operator Family Entropy bonus (rewards balanced multi-family combinations)
            total_ops = sum(family_counts.values())
            if total_ops > 0 and family_coverage > 1:
                entropy = 0.0
                for cnt in family_counts.values():
                    p = cnt / total_ops
                    entropy -= p * math.log(p)
                score += int(entropy * 8)

            # 2. Generic AST Structural Novelty (no named-operator bonuses)
            subtrees = ASTDistanceCalculator._extract_subtrees(expr)
            distinct_subtrees = len(set(subtrees))
            score += min(15, int(distinct_subtrees * 0.6))
            dist_base = ASTDistanceCalculator.compute_distance(expr, "rank(close)")
            score += int(dist_base * 10)
            if prior_experiments:
                prior_exprs = [
                    p.expression for p in prior_experiments if getattr(p, "expression", None)
                ]
                if prior_exprs:
                    min_dist = min(
                        ASTDistanceCalculator.compute_distance(expr, p_expr)
                        for p_expr in prior_exprs[:10]
                    )
                    score += int(min_dist * 10)

            # 3. Turnover / Smoothing hygiene (generic, no named operator bias)
            turnover_risk = estimate_turnover_risk(expr)
            has_smoothing = (
                "smoothing_decay" in family_counts
                or "time_series" in family_counts
                or turnover_risk == "LOW"
            )
            if has_smoothing:
                score += 10
            elif turnover_risk == "HIGH":
                score -= 10

            # 4. Catalog-derived field category diversity
            matched_field_cats = {
                cat
                for cat, f_set in catalog_field_categories.items()
                if any(f in tokens for f in f_set)
            }
            score += len(matched_field_cats) * 5

            # 5. Dynamic hygiene constraints
            rank_count = low.count("rank(")
            if rank_count > 2:
                score -= 15 * (rank_count - 2)

            if "subtract(close,open)" in norm_expr or "close-open" in norm_expr:
                score -= 30

            return -score

        valid_unique_exprs: list[str] = []
        seen_raw_fingerprints: set[str] = set()

        for raw_expr in raw_expressions:
            validation = self.compiler.validate(raw_expr)
            if not validation.valid:
                rejected.append(raw_expr)
                continue
            norm_expr = validation.normalized_expression
            fp = hashlib.sha256(norm_expr.encode("utf-8")).hexdigest()
            if fp in seen_raw_fingerprints:
                rejected.append(raw_expr)
                continue
            seen_raw_fingerprints.add(fp)
            valid_unique_exprs.append(norm_expr)

        sorted_valid_exprs = sorted(valid_unique_exprs, key=_expression_priority)
        # Optional conservative historical tie-breaker; policy thresholds remain unchanged.
        if memory is not None and hasattr(memory, "score_candidate"):
            history = getattr(memory, "experiments", [])
            scored = [(score_candidate(expr, history).score, expr) for expr in sorted_valid_exprs]
            scored.sort(key=lambda pair: (-pair[0], pair[1]))
            sorted_valid_exprs = [expr for _, expr in scored]
        selected_exprs = _select_diverse_expressions(sorted_valid_exprs, self.max_candidates)

        for index, expression in enumerate(selected_exprs):
            candidate = self.compiler.compile(
                candidate_id=f"candidate-{packet.packet_id}-{index + 1}",
                expression=expression,
                lineage=[packet.packet_id, self.prompt_version],
            )
            seen.add(candidate.fingerprint)
            candidates.append(candidate)

        if not candidates:
            fallbacks = _catalog_fallback_expressions(
                self.compiler.catalog, self.max_candidates
            )

            for fb_idx, expression in enumerate(fallbacks):
                if len(candidates) >= self.max_candidates:
                    break
                candidate = self.compiler.compile(
                    candidate_id=f"candidate-{packet.packet_id}-fb-{fb_idx + 1}",
                    expression=expression,
                    lineage=[packet.packet_id, self.prompt_version],
                )
                if candidate.fingerprint not in seen:
                    seen.add(candidate.fingerprint)
                    candidates.append(candidate)

        usage_data = dict(self.client.last_usage)
        total_prompt_str = f"{system_prompt}\n\n{user_prompt}"
        usage_data["prompt_tokens_est"] = float(len(total_prompt_str.split()) * 1.3)
        usage_data["prompt_fields_count"] = float(len(prompt_fields))

        return GenerationResult(
            prompt_version=self.prompt_version,
            prompt_hash=prompt_hash,
            model_name=self.client.current_model_name,
            generated_at=datetime.now(timezone.utc),
            candidates=candidates,
            rejected_expressions=rejected,
            usage=usage_data,
        )


@dataclass
class MCTSNode:
    """Node representation in Monte Carlo Tree Search for expression mutation."""

    expression: str
    parent: MCTSNode | None = None
    children: list[MCTSNode] = field(default_factory=list)
    visits: int = 0
    value_sum: float = 0.0
    step: int = 0
    action: str = ""

    @property
    def mean_value(self) -> float:
        return self.value_sum / self.visits if self.visits > 0 else 0.0

    def ucb1(self, exploration: float = 1.414) -> float:
        if self.visits == 0:
            return float("inf")
        parent_visits = self.parent.visits if self.parent else 1
        return self.mean_value + exploration * math.sqrt(
            math.log(parent_visits) / self.visits
        )


class MCTSMutationEngine:
    """Multi-Step Monte Carlo Tree Search Mutation Engine for deep multi-step Alpha transformation."""

    def __init__(self, catalog: BrainCatalog | None = None) -> None:
        self.catalog = catalog or default_catalog()
        self.compiler = ExpressionCompiler(self.catalog)

    def evaluate_value(self, expression: str) -> float:
        """Value Function / Rollout Policy estimating expected Sharpe / quality score."""
        val = self.compiler.validate(expression)
        if not val.valid:
            return 0.0

        expr = val.normalized_expression
        score = 0.50

        # Estimated turnover risk evaluation
        risk = estimate_turnover_risk(expr)
        if risk == "LOW":
            score += 0.30
        elif risk == "MEDIUM":
            score += 0.10
        else:
            score -= 0.15

        # Decay / Smoothing filter evaluation
        if any(s in expr for s in ("ts_decay_linear", "ts_mean", "ts_decay_exp_window")):
            score += 0.20

        # Sector / Industry Neutralization & Group / Robust transform evaluation
        if "group_neutralize" in expr:
            score += 0.20
        elif any(op in expr for op in ("group_rank", "group_scale", "group_zscore")):
            score += 0.18
        elif any(op in expr for op in ("winsorize", "clip", "bucket")):
            score += 0.15

        # Microstructure / Volatility / Volume scaling evaluation
        if "volume" in expr or "ts_std_dev" in expr or "returns" in expr:
            score += 0.15

        # Penalize excessive depth or nested rank overload
        if val.operator_depth > 6 or val.rank_nesting_count > 2:
            score -= 0.25

        return max(0.0, score)

    def generate_step_mutations(self, expression: str, step: int) -> list[str]:
        """Generate candidate transformations targeted at a specific sequential mutation step."""
        val = self.compiler.validate(expression)
        if not val.valid:
            return []
        expr = val.normalized_expression
        candidates: list[str] = []

        # Step 1: Operator substitution across expanded families
        if step == 1 or step == 0:
            substitutions = [
                ("ts_rank", "ts_zscore"),
                ("ts_zscore", "ts_rank"),
                ("group_neutralize", "group_rank"),
                ("group_rank", "group_neutralize"),
                ("group_neutralize", "group_zscore"),
                ("group_rank", "group_scale"),
                ("group_zscore", "group_scale"),
                ("group_scale", "group_zscore"),
                ("subtract", "divide"),
                ("divide", "subtract"),
                ("ts_mean", "ts_decay_linear"),
                ("ts_decay_linear", "ts_mean"),
                ("ts_decay_linear", "ts_decay_exp_window"),
                ("ts_decay_exp_window", "ts_decay_linear"),
                ("ts_std_dev", "ts_av_diff"),
                ("ts_av_diff", "ts_std_dev"),
                ("ts_skewness", "ts_kurtosis"),
                ("ts_kurtosis", "ts_skewness"),
                ("ts_corr", "ts_covariance"),
                ("ts_covariance", "ts_corr"),
            ]
            for old_op, new_op in substitutions:
                if old_op in expr:
                    cand = expr.replace(old_op, new_op)
                    c_val = self.compiler.validate(cand)
                    if c_val.valid and c_val.normalized_expression != expr:
                        candidates.append(c_val.normalized_expression)

        # Step 2: Lookback period tuning (10 -> 20, 5 -> 10, etc.)
        if step == 2 or step == 0:
            windows = ["5", "10", "15", "20"]
            for w in windows:
                for target_w in ["10", "20", "15", "5"]:
                    if w != target_w and (f",{w})" in expr or f", {w})" in expr):
                        cand = expr.replace(f",{w})", f",{target_w})").replace(
                            f", {w})", f",{target_w})"
                        )
                        c_val = self.compiler.validate(cand)
                        if c_val.valid and c_val.normalized_expression != expr:
                            candidates.append(c_val.normalized_expression)

        # Step 3: Add smoothing filter or robust transform
        if step == 3 or step == 0:
            if not any(s in expr for s in ("ts_decay_linear", "ts_mean", "ts_decay_exp_window")):
                for d in [5, 10, 15]:
                    for smooth_op in ["ts_decay_linear", "ts_mean", "ts_decay_exp_window"]:
                        c1 = f"{smooth_op}({expr}, {d})"
                        c_val = self.compiler.validate(c1)
                        if c_val.valid:
                            candidates.append(c_val.normalized_expression)
            if "winsorize" not in expr and "clip" not in expr:
                c1 = f"winsorize({expr}, 3)"
                c_val = self.compiler.validate(c1)
                if c_val.valid:
                    candidates.append(c_val.normalized_expression)

        # Step 4: Sector neutralization or group transforms / capital / volume weighting
        if step == 4 or step == 0:
            if not any(g in expr for g in ("group_neutralize", "group_rank", "group_scale", "group_zscore")):
                for grp in ["subindustry", "industry"]:
                    for grp_op in ["group_neutralize", "group_rank", "group_zscore", "group_scale"]:
                        c = f"{grp_op}({expr}, {grp})"
                        c_val = self.compiler.validate(c)
                        if c_val.valid:
                            candidates.append(c_val.normalized_expression)

            if "volume" not in expr:
                c1 = f"multiply({expr}, ts_rank(volume, 5))"
                c_val = self.compiler.validate(c1)
                if c_val.valid:
                    candidates.append(c_val.normalized_expression)

        return list(dict.fromkeys(candidates))

    def mutate(
        self, expression: str, depth: int = 3, iterations: int = 30, *, random_seed: int = 0
    ) -> str:
        """Perform MCTS search for a 3-5 step deep sequential mutation."""
        root_val = self.compiler.validate(expression)
        init_expr = root_val.normalized_expression if root_val.valid else expression
        root_score = self.evaluate_value(init_expr)

        root = MCTSNode(expression=init_expr, visits=1, value_sum=root_score, step=0)
        rng = random.Random(random_seed)

        for _ in range(iterations):
            # 1. Selection
            node = root
            while node.children:
                node = max(node.children, key=lambda c: c.ucb1())

            # 2. Expansion
            if node.step < depth:
                next_step = node.step + 1
                mutations = self.generate_step_mutations(node.expression, step=next_step)
                for mut in mutations:
                    if not any(c.expression == mut for c in node.children):
                        child = MCTSNode(expression=mut, parent=node, step=next_step)
                        node.children.append(child)

                if node.children:
                    ranked = sorted(node.children, key=lambda c: (-c.ucb1(), c.expression))
                    node = ranked[rng.randrange(len(ranked))]

            # 3. Rollout / Simulation
            val_score = self.evaluate_value(node.expression)

            # 4. Backpropagation
            curr: MCTSNode | None = node
            while curr is not None:
                curr.visits += 1
                curr.value_sum += val_score
                curr = curr.parent

        all_nodes: list[MCTSNode] = []

        def _collect(n: MCTSNode) -> None:
            all_nodes.append(n)
            for c in n.children:
                _collect(c)

        _collect(root)
        best_node = max(all_nodes, key=lambda n: self.evaluate_value(n.expression))
        return best_node.expression


def run_multi_generation_evolution_cycle(
    candidate: AlphaCandidate | str,
    population: AlphaPopulation | None = None,
    max_generations: int = 3,
    target_sharpe: float = 1.80,
    catalog: BrainCatalog | None = None,
    evaluator_func: Any | None = None,
    random_seed: int = 0,
    run_id: str = "run-unknown",
    iteration_id: str = "iteration-1",
) -> tuple[AlphaPopulation, str]:
    """Run multi-generation evolution combining AST Crossover and MCTS Mutation.

    Evolves parent candidates (Sharpe > 1.20) into F1 offspring to reach target Sharpe > 1.80.
    """
    cat = catalog or default_catalog()
    compiler = ExpressionCompiler(cat)
    genetic_engine = ASTGeneticEngine(cat)
    mcts_engine = MCTSMutationEngine(cat)

    pop = population or AlphaPopulation(random_seed=random_seed, run_id=run_id, iteration_id=iteration_id)
    if population is not None:
        pop.random_seed = random_seed
        pop.run_id = run_id
        pop.iteration_id = iteration_id
    initial_expr = (
        candidate.expression
        if isinstance(candidate, AlphaCandidate)
        else str(candidate)
    )

    val = compiler.validate(initial_expr)
    clean_init = val.normalized_expression if val.valid else initial_expr

    if not pop.individuals:
        init_val_score = mcts_engine.evaluate_value(clean_init)
        pop.add_individual(clean_init, {"sharpe": 1.25, "fitness": init_val_score})

    for gen_idx in range(max_generations):
        best_ind = pop.get_best_individual()
        raw_best_sharpe = best_ind.metrics.get("sharpe") if best_ind else None
        best_sharpe = (
            float(raw_best_sharpe)
            if isinstance(raw_best_sharpe, (int, float))
            else 0.0
        )
        if best_ind and best_sharpe >= target_sharpe:
            break

        # Select parents (prefer parents with Sharpe >= 1.20)
        parents = pop.select_parents_tournament(k=2, tournament_size=3, random_seed=random_seed, run_id=run_id, iteration_id=iteration_id)
        if len(parents) < 2:
            parent1_expr = clean_init
            parent2_expr = clean_init
        else:
            parent1_expr = parents[0].expression
            parent2_expr = parents[1].expression

        # 1. AST Crossover
        crossover_f1 = genetic_engine.crossover(parent1_expr, parent2_expr)

        # 2. MCTS Mutation on parent1 and parent2
        mutated_p1 = mcts_engine.mutate(parent1_expr, depth=3, iterations=20, random_seed=random_seed)
        mutated_p2 = mcts_engine.mutate(parent2_expr, depth=3, iterations=20, random_seed=random_seed + 1)

        generation_candidates = list(dict.fromkeys(crossover_f1 + [mutated_p1, mutated_p2]))

        for expr in generation_candidates:
            c_val = compiler.validate(expr)
            if not c_val.valid:
                continue
            norm_expr = c_val.normalized_expression

            if evaluator_func is not None:
                metrics = evaluator_func(norm_expr)
            else:
                score = mcts_engine.evaluate_value(norm_expr)
                estimated_sharpe = 1.30 + score * 0.70
                metrics = {
                    "sharpe": round(estimated_sharpe, 2),
                    "fitness": round(score, 2),
                }

            pop.add_individual(norm_expr, metrics=metrics)

        pop.advance_generation(keep_top=25)

    best_result = pop.get_best_individual()
    best_expr = best_result.expression if best_result else clean_init
    return pop, best_expr

def generate_genetic_variants(
    expression: str,
    partner_expression: str | None = None,
    catalog: BrainCatalog | None = None,
    llm_generator: Any | None = None,
    max_variants: int = 6,
    include_exploration_jump: bool = False,
) -> list[str]:
    """Generate diverse genetic variants combining AST crossover, subtree mutation, and operator perturbation.

    Integrates LLM-guided exploration and orthogonal exploration jump to escape local optima.
    """
    cat = catalog or default_catalog()
    compiler = ExpressionCompiler(cat)
    val = compiler.validate(expression)
    if not val.valid:
        return []
    clean_expr = val.normalized_expression

    genetic_engine = ASTGeneticEngine(cat)
    variants: list[str] = []
    seen: set[str] = {clean_expr}

    def _add(cand: str) -> None:
        c_val = compiler.validate(cand)
        if c_val.valid and c_val.normalized_expression not in seen:
            seen.add(c_val.normalized_expression)
            variants.append(c_val.normalized_expression)

    # 1. AST Subtree Crossover if partner expression is available
    if partner_expression:
        crossover_res = genetic_engine.crossover(
            clean_expr, partner_expression, max_offspring=max_variants
        )
        for cand in crossover_res:
            _add(cand)
            if len(variants) >= max_variants:
                return variants[:max_variants]

    # 2. AST Subtree Mutation
    mut_res = genetic_engine.subtree_mutation(clean_expr, max_variants=max_variants)
    for cand in mut_res:
        _add(cand)
        if len(variants) >= max_variants:
            return variants[:max_variants]

    # 3. AST Operator Perturbation
    pert_res = genetic_engine.operator_perturbation(clean_expr)
    for cand in pert_res:
        _add(cand)
        if len(variants) >= max_variants:
            return variants[:max_variants]

    # 4. Exploration Jump if requested or variants pool is sparse
    if include_exploration_jump or len(variants) < 2:
        jump_cand = genetic_engine.exploration_jump(clean_expr)
        _add(jump_cand)

    return variants[:max_variants]
