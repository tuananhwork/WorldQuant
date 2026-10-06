"""Autonomous Research Manager application service.

Decides WHERE to allocate research budget across hypotheses and branches,
enforcing hard budget gates, factor cartography, and multi-criteria opportunities.
"""

from __future__ import annotations

import hashlib
import logging
import math
import re
import uuid
from collections.abc import Sequence
from typing import Any

from brain_research.domain.manager import (
    FactorCartography,
    FactorTheme,
    HypothesisScoreCard,
    ResearchAction,
    ResearchAllocation,
    ResearchBudget,
    ResearchOpportunity,
)
from brain_research.domain.memory import ResearchMemory
from brain_research.domain.models import (
    Experiment,
    HypothesisStatus,
    ResearchFinding,
    ResearchGoal,
    ResearchHypothesis,
    ResearchPacket,
)
from brain_research.domain.portfolio import PortfolioAssessment
from brain_research.domain.robustness import RobustnessReport, RobustnessStatus

logger = logging.getLogger(__name__)


class ResearchOpportunityEngine:
    """Discovers, scores, and ranks quantitative research opportunities."""

    DYNAMIC_THEME_TEMPLATES: dict[FactorTheme, list[dict[str, Any]]] = {
        FactorTheme.PRICE_MOMENTUM_REVERSAL: [
            {
                "title": "Short-to-Medium Term Price Momentum & Mean Reversion",
                "rationale": (
                    "Exploiting investor overreaction and momentum cascades across "
                    "multi-day price intervals with decay smoothing."
                ),
                "target_categories": ["Price Volume"],
                "target_keywords": [
                    "momentum",
                    "reversal",
                    "drift",
                    "trend",
                    "cascade",
                    "exhaustion",
                ],
                "suggested_operators": [
                    "ts_decay_linear",
                    "ts_mean",
                    "rank",
                    "ts_delta",
                ],
            },
            {
                "title": "Cross-Sectional Residual Velocity & Acceleration Drift",
                "rationale": (
                    "Capturing intermediate price continuation while hedging systematic "
                    "factor beta through decay-weighted velocity."
                ),
                "target_categories": ["Price Volume"],
                "target_keywords": [
                    "velocity",
                    "acceleration",
                    "drift",
                    "residual",
                    "continuation",
                ],
                "suggested_operators": [
                    "ts_delta",
                    "rank",
                    "ts_decay_linear",
                    "group_neutralize",
                ],
            },
            {
                "title": "Multi-Horizon Trend Exhaustion & Contrarian Reversal",
                "rationale": (
                    "Identifying statistically stretched price trends prone to sharp "
                    "mean reversion at localized support and resistance bounds."
                ),
                "target_categories": ["Price Volume"],
                # Keep the price-reversal opportunity out of the generic
                # ``spread`` proxy path: that lexical hint can resolve to a
                # fundamental debt-basis field even though this opportunity
                # is allocated price/volume fields.
                "target_keywords": [
                    "reversal",
                    "exhaustion",
                    "support",
                    "resistance",
                    "contrarian",
                ],
                "suggested_operators": [
                    "ts_rank",
                    "ts_decay_linear",
                    "rank",
                    "ts_zscore",
                ],
            },
        ],
        FactorTheme.VOLUME_LIQUIDITY: [
            {
                "title": "Volume-Weighted Liquidity Imbalance & Order Flow",
                "rationale": (
                    "Capturing informed institutional flow and abnormal turnover "
                    "divergences normalized by volume and market activity."
                ),
                "target_categories": ["Price Volume"],
                "target_keywords": [
                    "liquidity",
                    "imbalance",
                    "turnover",
                    "order_flow",
                    "depth",
                    "spread",
                ],
                "suggested_operators": [
                    "multiply",
                    "divide",
                    "ts_decay_linear",
                    "rank",
                    "group_rank",
                ],
            },
            {
                "title": "Abnormal Turnover Shock & Institutional Accumulation",
                "rationale": (
                    "Detecting anomalous volume surges relative to trailing baselines "
                    "indicating unannounced institutional position building."
                ),
                "target_categories": ["Price Volume"],
                "target_keywords": [
                    "turnover",
                    "shock",
                    "accumulation",
                    "volume",
                    "abnormal",
                    "surge",
                ],
                "suggested_operators": ["divide", "ts_mean", "rank", "group_rank"],
            },
            {
                "title": "Microstructure Friction & Illiquidity Premium Spread",
                "rationale": (
                    "Exploiting cross-sectional returns dispersion driven by inventory "
                    "imbalances and temporary liquidity scarcity."
                ),
                "target_categories": ["Price Volume"],
                "target_keywords": [
                    "illiquidity",
                    "friction",
                    "spread",
                    "inventory",
                    "short_interest",
                    "borrow_fee",
                ],
                "suggested_operators": [
                    "rank",
                    "ts_decay_linear",
                    "divide",
                    "group_neutralize",
                ],
            },
        ],
        FactorTheme.FUNDAMENTAL_VALUATION: [
            {
                "title": "Cross-Sectional Fundamental Valuation & Yield Disparities",
                "rationale": (
                    "Exploiting cash-flow, book value, and earnings mispricings "
                    "relative to industry peers with low portfolio turnover."
                ),
                "target_categories": ["Fundamental"],
                "target_keywords": [
                    "valuation",
                    "yield",
                    "multiple",
                    "cash_flow",
                    "enterprise_value",
                    "book_value",
                ],
                "suggested_operators": [
                    "group_rank",
                    "group_neutralize",
                    "rank",
                    "divide",
                ],
            },
            {
                "title": "Enterprise Multiple Disconnect & Cash Flow Yield Spread",
                "rationale": (
                    "Isolating enterprise value discounts relative to operational "
                    "cash generation within standardized industry cohorts."
                ),
                "target_categories": ["Fundamental"],
                "target_keywords": [
                    "enterprise_value",
                    "cash_flow",
                    "fcf",
                    "operating_cash",
                    "ebitda",
                    "multiple",
                ],
                "suggested_operators": [
                    "divide",
                    "group_rank",
                    "group_neutralize",
                    "rank",
                ],
            },
            {
                "title": "Asset Tangibility & Book-to-Market Disparity Arbitrage",
                "rationale": (
                    "Capitalizing on balance sheet conservatism where tangible book "
                    "values significantly deviate from equity valuation."
                ),
                "target_categories": ["Fundamental"],
                "target_keywords": [
                    "tangibility",
                    "book_value",
                    "balance_sheet",
                    "liabilities",
                    "assets",
                    "arbitrage",
                ],
                "suggested_operators": [
                    "group_neutralize",
                    "group_zscore",
                    "rank",
                    "divide",
                ],
            },
        ],
        FactorTheme.QUALITY_PROFITABILITY: [
            {
                "title": "High-Quality Capital Efficiency & Profitability Spread",
                "rationale": (
                    "High ROIC, margin expansion, and asset turnover compounding "
                    "over distressed and low-quality sector peers."
                ),
                "target_categories": ["Fundamental"],
                "target_keywords": [
                    "capital_efficiency",
                    "profitability",
                    "roic",
                    "margin_expansion",
                    "asset_turnover",
                ],
                "suggested_operators": [
                    "group_rank",
                    "group_zscore",
                    "rank",
                    "ts_decay_linear",
                ],
            },
            {
                "title": "DuPont Margin Decomposition & Operating Efficiency Vector",
                "rationale": (
                    "Deconstructing return on equity into asset efficiency and operational "
                    "margin trajectories to surface quality leaders."
                ),
                "target_categories": ["Fundamental"],
                "target_keywords": [
                    "margin",
                    "operating_efficiency",
                    "dupont",
                    "turnover",
                    "profit_margin",
                ],
                "suggested_operators": [
                    "multiply",
                    "group_rank",
                    "rank",
                    "ts_decay_linear",
                ],
            },
            {
                "title": "Cash Flow Earnings Quality & Accrual Persistence Arbitrage",
                "rationale": (
                    "Differentiating genuine economic earnings from working capital "
                    "accrual distortions across reporting entities."
                ),
                "target_categories": ["Fundamental"],
                "target_keywords": [
                    "earnings_quality",
                    "accrual",
                    "operating_cash",
                    "working_capital",
                    "persistence",
                ],
                "suggested_operators": ["subtract", "divide", "group_rank", "rank"],
            },
        ],
        FactorTheme.ANALYST_SENTIMENT: [
            {
                "title": "Analyst Consensus Revisions & Estimate Drift",
                "rationale": (
                    "Post-earnings announcement drift and revision momentum from "
                    "institutional analyst consensus updates."
                ),
                "target_categories": ["Analyst", "News"],
                "target_keywords": [
                    "revision",
                    "estimate",
                    "consensus",
                    "target_price",
                    "earnings_drift",
                    "recommendation",
                ],
                "suggested_operators": [
                    "ts_delta",
                    "divide",
                    "rank",
                    "group_neutralize",
                ],
            },
            {
                "title": "Sell-Side Disagreement & Target Price Revision Velocity",
                "rationale": (
                    "Exploiting rate-of-change in broker target prices and estimate "
                    "dispersion ahead of scheduled quarterly updates."
                ),
                "target_categories": ["Analyst", "News"],
                "target_keywords": [
                    "target_price",
                    "revision_velocity",
                    "disagreement",
                    "broker",
                    "dispersion",
                ],
                "suggested_operators": ["ts_delta", "group_rank", "rank", "divide"],
            },
            {
                "title": "Earnings Surprise Drift & Long-Horizon Consensus Migration",
                "rationale": (
                    "Capturing persistent equity price continuation following clustered "
                    "positive multi-analyst estimate upgrades."
                ),
                "target_categories": ["Analyst", "News"],
                "target_keywords": [
                    "surprise",
                    "consensus_migration",
                    "upgrade",
                    "earnings",
                    "analyst_drift",
                ],
                "suggested_operators": [
                    "rank",
                    "ts_decay_linear",
                    "group_neutralize",
                    "ts_delta",
                ],
            },
        ],
        FactorTheme.VOLATILITY_RISK: [
            {
                "title": "Idiosyncratic Volatility Anomalies & Tail Hedging",
                "rationale": (
                    "Risk-premium capture from market demand for lottery-like high "
                    "volatility stocks versus stable quality equities."
                ),
                "target_categories": ["Option", "Price Volume"],
                "target_keywords": [
                    "idiosyncratic_volatility",
                    "tail_risk",
                    "volatility",
                    "skew",
                    "hedging",
                ],
                "suggested_operators": ["ts_std_dev", "ts_rank", "rank", "multiply"],
            },
            {
                "title": "Downside Volatility Asymmetry & Semivariance Premium",
                "rationale": (
                    "Penalizing downside return dispersion while harvesting the premium "
                    "generated by high lottery-demand equity assets."
                ),
                "target_categories": ["Option", "Price Volume"],
                "target_keywords": [
                    "downside_volatility",
                    "semivariance",
                    "asymmetry",
                    "lottery_demand",
                    "tail",
                ],
                "suggested_operators": [
                    "ts_std_dev",
                    "rank",
                    "group_neutralize",
                    "multiply",
                ],
            },
            {
                "title": "Implied Volatility Surface Skew & Tail Risk Differential",
                "rationale": (
                    "Exploiting pricing divergences between option-implied tail protection "
                    "demand and realized cross-sectional volatility."
                ),
                "target_categories": ["Option", "Price Volume"],
                "target_keywords": [
                    "implied_volatility",
                    "iv_skew",
                    "tail_risk",
                    "surface_skew",
                    "put_call",
                ],
                "suggested_operators": [
                    "subtract",
                    "rank",
                    "ts_decay_linear",
                    "group_rank",
                ],
            },
        ],
        FactorTheme.MACRO_CROSS_ASSET: [
            {
                "title": "Intermarket Macro Shifts & Sector Rotation",
                "rationale": (
                    "Cross-asset spillover and economic regime shifts driving industry "
                    "leadership and sector return differentials."
                ),
                "target_categories": ["Model", "Price Volume"],
                "target_keywords": [
                    "beta",
                    "correlation",
                    "returns",
                    "volume",
                    "market",
                ],
                "suggested_operators": [
                    "ts_delta",
                    "rank",
                    "group_neutralize",
                    "ts_decay_linear",
                ],
            },
            {
                "title": "Commodity & Interest Rate Yield Curve Transmission",
                "rationale": (
                    "Term structure steepening and energy shocks dictating "
                    "cross-sectional factor spreads and cyclical rotation."
                ),
                "target_categories": ["Model", "Fundamental"],
                "target_keywords": [
                    "beta",
                    "correlation",
                    "sales",
                    "operating_income",
                    "returns",
                ],
                "suggested_operators": [
                    "ts_delta",
                    "multiply",
                    "rank",
                    "group_neutralize",
                ],
            },
            {
                "title": "Cross-Asset Market Sensitivity & Factor Dispersal Dynamics",
                "rationale": (
                    "Market beta dislocation and correlation shifts "
                    "inducing persistent capital reallocations across industries."
                ),
                "target_categories": ["Model", "Price Volume"],
                "target_keywords": [
                    "beta",
                    "correlation",
                    "adv20",
                    "cap",
                    "volatility",
                ],
                "suggested_operators": [
                    "ts_decay_linear",
                    "rank",
                    "divide",
                    "group_rank",
                ],
            },
        ],
    }

    THEME_TEMPLATES: dict[FactorTheme, dict[str, Any]] = {
        theme: variants[0] for theme, variants in DYNAMIC_THEME_TEMPLATES.items()
    }

    @classmethod
    def get_dynamic_theme_template(
        cls,
        theme: FactorTheme,
        cartography: FactorCartography | None = None,
        offset_seed: int = 0,
    ) -> dict[str, Any]:
        """Dynamically resolve diverse titles, rationales, and fields based on cartography state and offset."""
        variants = cls.DYNAMIC_THEME_TEMPLATES.get(theme)
        if not variants:
            return cls.THEME_TEMPLATES.get(theme, {})

        exp_count = cartography.get_experiment_count(theme) if cartography else 0
        total_exps = (
            sum(cartography.theme_experiment_counts.values())
            if cartography and hasattr(cartography, "theme_experiment_counts")
            else 0
        )
        port_count = (
            cartography.get_effective_portfolio_count(theme) if cartography else 0
        )
        fail_patterns = (
            cartography.theme_failure_patterns.get(theme.value, [])
            if cartography
            else []
        )

        key = f"{theme.value}:{exp_count}:{total_exps}:{port_count}:{len(fail_patterns)}:{offset_seed}"
        hash_val = int(hashlib.sha256(key.encode("utf-8")).hexdigest()[:8], 16)
        idx = int(exp_count * 3 + total_exps + int(port_count) + hash_val) % len(
            variants
        )
        return variants[idx]

    @classmethod
    def _derive_theme_candidate_fields(
        cls, theme: FactorTheme, descriptors: list[Any]
    ) -> tuple[list[str], list[Any]]:
        """Derive candidate field names and matched descriptors for a FactorTheme from catalog metadata."""
        matched_names: list[str] = []
        matched_descriptors: list[Any] = []

        for f in descriptors:
            name = str(
                getattr(f, "name", None)
                or (f.get("name") if isinstance(f, dict) else str(f))
            )
            cat_raw = str(
                getattr(f, "category", None)
                or (f.get("category") if isinstance(f, dict) else "")
                or ""
            )
            desc = str(
                getattr(f, "description", None)
                or (f.get("description") if isinstance(f, dict) else "")
                or ""
            ).lower()
            role = str(
                getattr(f, "field_role", None)
                or (f.get("field_role") if isinstance(f, dict) else "")
                or ""
            ).lower()
            dtype = str(
                getattr(f, "data_type", None)
                or (f.get("data_type") if isinstance(f, dict) else "")
                or ""
            ).lower()

            if (
                dtype == "group"
                or cat_raw.upper().replace("-", "_") == "CLASSIFICATION"
            ):
                continue

            cat_norm = cat_raw.upper().replace("-", "_").replace(" ", "_")
            name_lower = name.lower()
            text = f"{name_lower} {desc} {role}"
            tokens = set(re.findall(r"[a-z0-9_]+", text))

            is_match = False

            if theme == FactorTheme.PRICE_MOMENTUM_REVERSAL:
                if (
                    any(
                        c in cat_norm
                        for c in [
                            "PRICE",
                            "MOMENTUM",
                            "REVERSAL",
                            "RETURNS",
                            "TECHNICAL",
                        ]
                    )
                    and cat_norm != "PRICE_VOLUME"
                ):
                    is_match = True
                elif cat_norm == "PRICE_VOLUME":
                    if any(
                        k in name_lower
                        for k in [
                            "close",
                            "open",
                            "high",
                            "low",
                            "return",
                            "vwap",
                            "price",
                            "split",
                            "dividend",
                        ]
                    ):
                        is_match = True
                elif not cat_norm or cat_norm in {
                    "UNKNOWN",
                    "OTHER",
                    "CUSTOM",
                    "DEFAULT",
                }:
                    if any(
                        k in tokens
                        for k in [
                            "momentum",
                            "reversal",
                            "trend",
                            "drift",
                            "close",
                            "open",
                            "high",
                            "low",
                            "returns",
                            "vwap",
                        ]
                    ):
                        is_match = True
                    elif name_lower in {
                        "close",
                        "open",
                        "high",
                        "low",
                        "returns",
                        "vwap",
                    }:
                        is_match = True
                elif any(k in tokens for k in ["momentum", "reversal", "drift"]):
                    is_match = True

            elif theme == FactorTheme.VOLUME_LIQUIDITY:
                if any(
                    c in cat_norm
                    for c in [
                        "VOLUME",
                        "LIQUIDITY",
                        "MICROSTRUCTURE",
                        "ORDER_FLOW",
                        "TURNOVER",
                    ]
                ) and cat_norm not in {"PRICE_VOLUME", "NEWS_SENTIMENT"}:
                    is_match = True
                elif cat_norm == "PRICE_VOLUME":
                    if any(
                        k in name_lower
                        for k in ["volume", "adv", "turnover", "vwap", "sharesout"]
                    ):
                        is_match = True
                elif not cat_norm or cat_norm in {
                    "UNKNOWN",
                    "OTHER",
                    "CUSTOM",
                    "DEFAULT",
                }:
                    if any(
                        k in tokens
                        for k in [
                            "volume",
                            "adv",
                            "adv20",
                            "adv60",
                            "turnover",
                            "liquidity",
                            "illiquidity",
                            "vwap",
                            "order_flow",
                            "order",
                            "depth",
                            "spread",
                            "borrow_fee",
                            "short_interest",
                        ]
                    ):
                        is_match = True
                    elif name_lower in {
                        "volume",
                        "adv20",
                        "adv60",
                        "turnover",
                        "vwap",
                        "close",
                    }:
                        is_match = True
                elif any(
                    k in tokens for k in ["liquidity", "order_flow", "illiquidity"]
                ):
                    is_match = True

            elif theme == FactorTheme.FUNDAMENTAL_VALUATION:
                if any(
                    c in cat_norm for c in ["VALUATION", "BALANCE_SHEET", "CASH_FLOW"]
                ):
                    is_match = True
                elif cat_norm in {"FUNDAMENTAL_BASIC", "FUNDAMENTAL"}:
                    is_match = True
                elif cat_norm == "FINANCIAL_RATIOS":
                    if any(
                        k in name_lower
                        for k in [
                            "pe",
                            "pb",
                            "ev",
                            "ebitda",
                            "book",
                            "debt",
                            "ratio",
                            "equity",
                            "current_ratio",
                            "debt_to_equity",
                        ]
                    ):
                        is_match = True
                elif not cat_norm or cat_norm in {
                    "UNKNOWN",
                    "OTHER",
                    "CUSTOM",
                    "DEFAULT",
                }:
                    if any(
                        k in tokens
                        for k in [
                            "valuation",
                            "book_value",
                            "pe_ratio",
                            "pb_ratio",
                            "ev_ebitda",
                            "cash_flow",
                            "pe",
                            "pb",
                            "ebitda",
                            "sales",
                            "assets",
                            "liabilities",
                            "debt",
                            "equity",
                            "capex",
                            "fcf",
                            "book",
                        ]
                    ):
                        is_match = True
                    elif name_lower in {
                        "pe",
                        "pb",
                        "ev_ebitda",
                        "book_value",
                        "roe",
                        "fcf",
                        "sales",
                        "equity",
                        "capex",
                        "assets",
                        "inventory",
                        "liabilities",
                        "cashflow_op",
                        "net_income",
                        "working_capital",
                        "ebitda",
                    }:
                        is_match = True
                elif any(
                    k in tokens
                    for k in [
                        "valuation",
                        "book_value",
                        "pe_ratio",
                        "pb_ratio",
                        "ev_ebitda",
                    ]
                ):
                    is_match = True

            elif theme == FactorTheme.QUALITY_PROFITABILITY:
                if any(
                    c in cat_norm
                    for c in [
                        "PROFITABILITY",
                        "QUALITY",
                        "EARNINGS_QUALITY",
                        "CAPITAL_EFFICIENCY",
                    ]
                ):
                    is_match = True
                elif cat_norm == "FINANCIAL_RATIOS":
                    if any(
                        k in name_lower
                        for k in ["roe", "roic", "roa", "margin", "turnover"]
                    ):
                        is_match = True
                elif cat_norm in {"FUNDAMENTAL_BASIC", "FUNDAMENTAL"}:
                    if any(
                        k in name_lower
                        for k in ["net_income", "sales", "working_capital", "ebitda"]
                    ):
                        is_match = True
                elif not cat_norm or cat_norm in {
                    "UNKNOWN",
                    "OTHER",
                    "CUSTOM",
                    "DEFAULT",
                }:
                    if any(
                        k in tokens
                        for k in [
                            "quality",
                            "profitability",
                            "gross_margin",
                            "net_margin",
                            "operating_margin",
                            "roic",
                            "roe",
                            "roa",
                            "asset_turnover",
                            "net_income",
                            "gross_profit",
                            "efficiency",
                        ]
                    ):
                        is_match = True
                    elif name_lower in {
                        "gross_margin",
                        "net_income_growth",
                        "roic",
                        "asset_turnover",
                        "roe",
                        "fnd_roe",
                        "fnd_roa",
                        "net_income",
                    }:
                        is_match = True
                elif any(k in tokens for k in ["profitability", "capital_efficiency"]):
                    is_match = True

            elif theme == FactorTheme.ANALYST_SENTIMENT:
                if any(
                    c in cat_norm
                    for c in [
                        "ANALYST_ESTIMATES",
                        "ANALYST_SENTIMENT",
                        "NEWS_SENTIMENT",
                        "SENTIMENT",
                        "ESTIMATES",
                        "ESG_SUSTAINABILITY",
                        "SOCIAL",
                        "NEWS",
                    ]
                ):
                    is_match = True
                elif not cat_norm or cat_norm in {
                    "UNKNOWN",
                    "OTHER",
                    "CUSTOM",
                    "DEFAULT",
                }:
                    if any(
                        k in tokens
                        for k in [
                            "analyst",
                            "estimate",
                            "target_price",
                            "recommendation",
                            "revision",
                            "sentiment",
                            "buzz",
                            "consensus",
                            "esg",
                            "rating",
                            "eps",
                        ]
                    ):
                        is_match = True
                    elif name_lower in {
                        "target_price",
                        "eps_est_revisions",
                        "recommendation",
                        "earnings",
                        "est_eps",
                        "est_sales",
                        "est_ebitda",
                        "est_net_income",
                        "est_recommendation",
                        "eps_estimate",
                        "eps_revisions",
                        "sent_buzz",
                        "sent_sentiment_score",
                        "news_volume",
                        "sentiment_score",
                        "news_count",
                    }:
                        is_match = True
                elif any(
                    k in tokens
                    for k in ["sentiment", "analyst_consensus", "earnings_drift"]
                ):
                    is_match = True

            elif theme == FactorTheme.VOLATILITY_RISK:
                if any(
                    c in cat_norm
                    for c in [
                        "VOLATILITY_RISK",
                        "VOLATILITY",
                        "RISK",
                        "OPTIONS",
                        "DERIVATIVES",
                    ]
                ):
                    is_match = True
                elif cat_norm == "PRICE_VOLUME" and name_lower == "volume":
                    is_match = True
                elif cat_norm == "MACRO_MARKET" and name_lower == "beta":
                    is_match = True
                elif not cat_norm or cat_norm in {
                    "UNKNOWN",
                    "OTHER",
                    "CUSTOM",
                    "DEFAULT",
                }:
                    if any(
                        k in tokens
                        for k in [
                            "volatility",
                            "historical_volatility",
                            "iv_skew",
                            "skew",
                            "atr",
                            "stddev",
                            "std_dev",
                            "beta",
                            "risk",
                            "drawdown",
                            "variance",
                            "tail",
                        ]
                    ):
                        is_match = True
                    elif name_lower in {
                        "historical_volatility",
                        "iv_skew",
                        "atr",
                        "beta",
                        "volume",
                        "volatility",
                    }:
                        is_match = True
                elif any(k in tokens for k in ["volatility", "tail_risk", "iv_skew"]):
                    is_match = True

            elif theme == FactorTheme.MACRO_CROSS_ASSET:
                if any(
                    c in cat_norm
                    for c in [
                        "MACRO_MARKET",
                        "MACRO",
                        "CROSS_ASSET",
                        "COMMODITY",
                        "FIXED_INCOME",
                        "CURRENCY",
                        "ECONOMIC",
                    ]
                ):
                    if cat_norm != "MICROSTRUCTURE_SHORT":
                        is_match = True
                elif cat_norm == "PRICE_VOLUME" and name_lower in {"returns", "cap"}:
                    is_match = True
                elif not cat_norm or cat_norm in {
                    "UNKNOWN",
                    "OTHER",
                    "CUSTOM",
                    "DEFAULT",
                }:
                    if any(
                        k in tokens
                        for k in [
                            "macro",
                            "yield",
                            "yield_spread",
                            "oil",
                            "crude",
                            "sector_etf",
                            "etf",
                            "commodity",
                            "inflation",
                            "interest_rate",
                            "rate",
                            "currency",
                            "cross_asset",
                            "gdp",
                            "market_cap",
                        ]
                    ):
                        is_match = True
                    elif name_lower in {
                        "yield_spread",
                        "crude_oil",
                        "sector_etf_flows",
                        "returns",
                        "market_cap",
                        "beta",
                    }:
                        is_match = True
                elif any(k in tokens for k in ["macro", "cross_asset", "regime_shift"]):
                    is_match = True

            if is_match and name not in matched_names:
                matched_names.append(name)
                matched_descriptors.append(f)

        return matched_names, matched_descriptors

    def discover_and_rank(
        self,
        *,
        cartography: FactorCartography,
        memory: ResearchMemory,
        portfolio: PortfolioAssessment | None = None,
        catalog: Any | None = None,
    ) -> list[ResearchOpportunity]:
        """Score all Factor Themes and return ranked opportunities."""
        opportunities: list[ResearchOpportunity] = []

        total_exps = sum(cartography.theme_experiment_counts.values())

        avail_fields: set[str] = set()
        descriptors: list[Any] = []
        avail_ops: set[str] = set()

        if catalog is not None:
            # 1. Catalog validity: access field_names / fields without swallowing errors so failures propagate
            raw_field_names: Any = getattr(catalog, "field_names", None)
            if callable(raw_field_names):
                avail_fields = set(raw_field_names())
            elif isinstance(raw_field_names, (set, list, tuple, frozenset)):
                avail_fields = set(raw_field_names)
            elif raw_field_names is not None:
                try:
                    avail_fields = set(raw_field_names)
                except TypeError:
                    pass

            catalog_fields = getattr(catalog, "fields", None)
            if callable(catalog_fields):
                catalog_fields = catalog_fields()

            field_objs: list[Any] = []
            if catalog_fields:
                if isinstance(catalog_fields, dict):
                    field_objs = list(catalog_fields.values())
                elif isinstance(catalog_fields, (list, tuple, set)):
                    field_objs = list(catalog_fields)
                for f in field_objs:
                    name = getattr(f, "name", None) or (
                        f.get("name") if isinstance(f, dict) else None
                    )
                    if name:
                        avail_fields.add(str(name))

            raw_ops: Any = getattr(catalog, "operator_map", {})
            if callable(raw_ops):
                raw_ops = raw_ops()
            avail_ops = set(raw_ops.keys() if isinstance(raw_ops, dict) else raw_ops)

            # Fail-closed if catalog is supplied but empty
            if not avail_fields:
                return []

            seen_names: set[str] = set()
            for f in field_objs:
                name = getattr(f, "name", None) or (
                    f.get("name") if isinstance(f, dict) else None
                )
                if name and str(name) in avail_fields and str(name) not in seen_names:
                    descriptors.append(f)
                    seen_names.add(str(name))
            for name in sorted(avail_fields):
                if name not in seen_names:
                    descriptors.append({"name": name})
                    seen_names.add(name)

        for theme in FactorTheme:
            exp_count = cartography.get_experiment_count(theme)
            failure_rate = cartography.get_failure_rate(theme)
            rejection_patterns = cartography.theme_failure_patterns.get(theme.value, [])
            portfolio_count = cartography.get_effective_portfolio_count(theme)

            meta = self.get_dynamic_theme_template(
                theme,
                cartography=cartography,
                offset_seed=total_exps,
            )

            # Derive candidate fields: when catalog is supplied, use catalog field metadata without theme template bias
            matched_descriptors: list[Any] = []
            if catalog is not None:
                cand_fields, matched_descriptors = self._derive_theme_candidate_fields(
                    theme, descriptors
                )
            else:
                from brain_research.domain.alpha import default_catalog

                cat_obj = default_catalog()
                default_descriptors = cat_obj.fields
                cand_fields, matched_descriptors = self._derive_theme_candidate_fields(
                    theme, default_descriptors
                )
                if not cand_fields:
                    cand_fields = list(meta.get("target_keywords", []))

            # Filter/resolve candidate_fields against official catalog field names to prevent unresolved_catalog_field
            cat_avail = set(avail_fields)
            if not cat_avail and catalog is None:
                from brain_research.domain.alpha import default_catalog

                cat_avail = set(default_catalog().field_names)
            if cand_fields:
                from brain_research.application.generation import (
                    _resolve_catalog_fields,
                )
                from brain_research.domain.alpha import default_catalog

                target_cat = catalog if catalog is not None else default_catalog()
                resolved_cands, _ = _resolve_catalog_fields(target_cat, cand_fields)
                if resolved_cands:
                    cand_fields = resolved_cands
                elif matched_descriptors:
                    desc_valid = [
                        getattr(d, "name", None)
                        or (d.get("name") if isinstance(d, dict) else str(d))
                        for d in matched_descriptors
                    ]
                    cand_fields = [
                        f for f in desc_valid if f and f in cat_avail
                    ] or cand_fields

            if not cand_fields:
                continue

            # 1. Failure Penalty: Penalize repeated structural failures
            failure_penalty = 0.0
            if exp_count > 0:
                failure_penalty = min(1.0, failure_rate * 0.50)
                if exp_count >= 3 and failure_rate >= 0.80:
                    failure_penalty = min(
                        1.0, failure_penalty + 0.35 + 0.10 * (exp_count - 3)
                    )
                if "HIGH_TURNOVER" in rejection_patterns and exp_count >= 2:
                    failure_penalty = min(1.0, failure_penalty + 0.15)

            # 2. Satiation Penalty: Prevent over-concentration
            satiation_penalty = 0.0
            if portfolio_count > 0:
                satiation_penalty = min(0.70, portfolio_count * 0.35)

            # 3. Portfolio Orthogonality: Favor unrepresented themes
            portfolio_orthogonality = 1.0
            if portfolio is not None:
                existing_expressions = [
                    a.expression.lower()
                    for a in getattr(portfolio, "portfolio_alphas", [])
                ]
                theme_fields = [f.lower() for f in cand_fields]
                theme_represented = any(
                    any(tf in expr for tf in theme_fields)
                    for expr in existing_expressions
                )
                if theme_represented or portfolio_count > 0:
                    sat_factor = max(1, portfolio_count)
                    portfolio_orthogonality = max(0.20, 1.0 - 0.35 * sat_factor)

            # 4. Expected Value & Information Gain
            expected_value = 0.70
            if exp_count > 0 and failure_rate < 0.50:
                expected_value = 0.90
            elif failure_penalty > 0.40:
                expected_value = max(0.10, 0.40 - 0.20 * failure_penalty)

            expected_info_gain = (
                0.95 if exp_count == 0 else max(0.10, 0.70 - 0.15 * exp_count)
            )

            # 5. UCB Exploration Term: sqrt(ln(N+2) / (n_i + 1))
            log_n = math.log(max(2, total_exps + 2))
            ucb_term = (0.35 if exp_count == 0 else 0.25) * math.sqrt(
                log_n / (exp_count + 1)
            )

            # Multi-criteria score computation with UCB and anti-satiation
            raw_score = (
                (0.30 * expected_value)
                + (0.25 * expected_info_gain)
                + (0.20 * portfolio_orthogonality)
                + ucb_term
                - (0.40 * failure_penalty)
                - (0.35 * satiation_penalty)
            )
            final_score = round(max(0.01, min(1.0, raw_score)), 3)

            # Recommendations are evidence/catalog derived, never theme hardcoded.
            sugg_ops: list[str] = []
            if catalog is not None:
                for f_desc in matched_descriptors:
                    rec_ops = (
                        getattr(f_desc, "recommended_operators", None)
                        or (
                            f_desc.get("recommended_operators")
                            if isinstance(f_desc, dict)
                            else None
                        )
                        or []
                    )
                    for op in rec_ops:
                        if (not avail_ops or op in avail_ops) and op not in sugg_ops:
                            sugg_ops.append(op)

            opp_id = f"opp-{theme.value.lower()[:8]}-{uuid.uuid4().hex[:6]}"
            # Ensure candidate fields enforce non-price quota where possible
            balanced_fields = (
                enforce_non_price_field_quota(cand_fields, min_ratio=0.50)
                if cand_fields
                else cand_fields
            )
            target_cats = list(meta.get("target_categories", []))
            target_kws = list(meta.get("target_keywords", []))
            opportunities.append(
                ResearchOpportunity(
                    opportunity_id=opp_id,
                    theme=theme,
                    title=meta["title"],
                    economic_rationale=meta["rationale"],
                    candidate_fields=balanced_fields,
                    target_categories=target_cats,
                    target_keywords=target_kws,
                    suggested_operators=sugg_ops,
                    expected_value=round(expected_value, 2),
                    expected_information_gain=round(expected_info_gain, 2),
                    portfolio_orthogonality=round(portfolio_orthogonality, 2),
                    failure_penalty=round(failure_penalty, 2),
                    satiation_penalty=round(satiation_penalty, 2),
                    score=final_score,
                    status="OPEN",
                )
            )

        opportunities.sort(key=lambda o: o.score, reverse=True)
        return opportunities


class ResearchManager:
    """Strategic coordinator of autonomous quantitative research.

    Responsible for evaluating competing hypotheses, tracking budgets,
    discovering opportunities, and deciding high-value research allocations.
    """

    def __init__(
        self,
        *,
        memory: ResearchMemory | None = None,
        budget: ResearchBudget | None = None,
        opportunity_engine: ResearchOpportunityEngine | None = None,
    ) -> None:
        self.memory = memory or ResearchMemory()
        self.budget = budget or ResearchBudget()
        self.opportunity_engine = opportunity_engine or ResearchOpportunityEngine()

    def evaluate_hypotheses(
        self,
        hypotheses: Sequence[ResearchHypothesis],
        experiments: Sequence[Experiment],
        per_hypothesis_limit: int = 4,
    ) -> list[HypothesisScoreCard]:
        """Score each hypothesis based on empirical evidence and remaining potential."""
        scorecards: list[HypothesisScoreCard] = []

        for hyp in hypotheses:
            hyp_exps = [e for e in experiments if e.hypothesis_id == hyp.hypothesis_id]
            exp_count = len(hyp_exps)
            passed_count = sum(
                1 for e in hyp_exps if e.evaluation and e.evaluation.passed
            )
            sharpes = [
                e.metrics.get("sharpe", 0.0) for e in hyp_exps if "sharpe" in e.metrics
            ]
            best_sharpe = max(sharpes) if sharpes else 0.0
            fitnesses = [
                e.metrics.get("fitness", 0.0)
                for e in hyp_exps
                if "fitness" in e.metrics
            ]
            best_fitness = max(fitnesses) if fitnesses else 0.0
            turnovers = [
                e.metrics.get("turnover", 0.0)
                for e in hyp_exps
                if "turnover" in e.metrics
            ]
            avg_turnover = sum(turnovers) / len(turnovers) if turnovers else 0.0

            all_failures: list[str] = []
            for e in hyp_exps:
                all_failures.extend(e.rejection_reasons)

            rem_budget = max(0, per_hypothesis_limit - exp_count)
            is_exhausted = rem_budget <= 0 and passed_count == 0
            is_abandoned = hyp.status == HypothesisStatus.ABANDONED
            is_promising = best_sharpe >= 1.20 and avg_turnover <= 0.75

            # Multi-criteria scoring:
            score = 0.5
            if exp_count == 0:
                score = 0.80
            else:
                score += 0.35 * (best_sharpe / 2.0)
                score += 0.20 * (best_fitness / 2.0)
                if avg_turnover > 0.70:
                    score -= 0.25
                score += 0.15 * (rem_budget / max(1, per_hypothesis_limit))
                score -= 0.08 * len(all_failures)

            if is_exhausted or is_abandoned:
                score = 0.05
            elif is_promising:
                score = min(1.0, score + 0.30)

            scorecards.append(
                HypothesisScoreCard(
                    hypothesis_id=hyp.hypothesis_id,
                    statement=hyp.statement,
                    experiments_count=exp_count,
                    passed_count=passed_count,
                    best_sharpe=round(best_sharpe, 3),
                    best_fitness=round(best_fitness, 3),
                    average_turnover=round(avg_turnover, 3),
                    failure_count=len(all_failures),
                    failure_patterns=list(set(all_failures)),
                    remaining_hypothesis_budget=rem_budget,
                    score=round(max(0.01, min(1.0, score)), 3),
                    is_exhausted=is_exhausted,
                    is_promising=is_promising,
                    is_abandoned=is_abandoned,
                )
            )

        scorecards.sort(key=lambda s: s.score, reverse=True)
        return scorecards

    def should_pivot_theme(
        self,
        theme_key: str,
        experiments: list[Experiment],
        hypotheses: list[ResearchHypothesis],
    ) -> bool:
        """Determine if a theme has stalled and should trigger an Adaptive Theme Pivot (Phương án B)."""
        theme_upper = str(theme_key or "").strip().upper()
        if not theme_upper:
            return False

        # 1. Structural failure check: count recent experiments with CONCENTRATED_WEIGHT or SUB_UNIVERSE
        conc_failures = 0
        recent_exps = list(reversed(experiments))[:10]
        for exp in recent_exps:
            reasons = [
                str(r).upper() for r in (getattr(exp, "rejection_reasons", []) or [])
            ]
            if any("CONCENTRATED_WEIGHT" in r or "SUB_UNIVERSE" in r for r in reasons):
                conc_failures += 1
        if conc_failures >= 3:
            return True

        # 2. Hypothesis stagnation check: if 2+ hypotheses tried in this run without passing alphas
        theme_hyps = [
            h
            for h in hypotheses
            if str(getattr(h, "theme", "") or getattr(h, "title", "")).upper()
            == theme_upper
            or any(theme_upper in str(tag).upper() for tag in getattr(h, "tags", []))
        ]
        if len(theme_hyps) >= 2:
            theme_hyp_ids = {h.hypothesis_id for h in theme_hyps}
            has_passed_alpha = any(
                getattr(e, "hypothesis_id", None) in theme_hyp_ids
                and getattr(e, "decision", None) is not None
                and getattr(e.decision, "passed", False)
                for e in experiments
            )
            if not has_passed_alpha:
                return True

        # 3. High failure rate in cartography for this theme
        if self.memory and getattr(self.memory, "cartography", None):
            exp_count = self.memory.cartography.get_experiment_count(theme_upper)
            fail_rate = self.memory.cartography.get_failure_rate(theme_upper)
            if exp_count >= 4 and fail_rate >= 0.85:
                return True

        return False

    def allocate(
        self,
        *,
        goal: ResearchGoal,
        hypotheses: list[ResearchHypothesis],
        experiments: list[Experiment],
        findings: list[ResearchFinding] | None = None,
        latest_robustness: RobustnessReport | None = None,
        latest_portfolio: PortfolioAssessment | None = None,
        preferred_theme: str | None = None,
        packet: ResearchPacket | None = None,
        catalog: Any | None = None,
    ) -> ResearchAllocation:
        """Determine next strategic allocation with deterministic hard gates."""
        alloc_id = f"alloc-{uuid.uuid4().hex[:8]}"

        # 1. HARD GATE: Total budget check
        if not self.budget.can_allocate_experiment(1.0) or self.budget.is_exhausted:
            return ResearchAllocation(
                allocation_id=alloc_id,
                action=ResearchAction.TERMINATE,
                objective="Terminate research run: total experiment budget exhausted.",
                rationale=(
                    f"Total experiments consumed ({self.budget.experiments_consumed}) "
                    f"reached hard ceiling ({self.budget.max_total_experiments})."
                ),
                priority=10,
                expected_value=0.0,
                expected_information_gain=0.0,
                estimated_cost=0.0,
            )

        # 2. Check if candidate passed evaluation & needs Robustness/Portfolio/Promotion (ADR-166)
        if experiments:
            latest_exp = experiments[-1]
            if latest_exp.evaluation and latest_exp.evaluation.passed:
                cand_id = latest_exp.candidate.candidate_id if latest_exp.candidate else None
                # Check Robustness: only allocate if this specific candidate was not yet tested
                # and has not already yielded FRAGILE or FAILED (preventing Ghost Robustness Loop)
                is_same_candidate = (
                    latest_robustness is not None
                    and getattr(latest_robustness, "candidate_id", None) == cand_id
                )
                rob_status = getattr(latest_robustness, "status", None) if is_same_candidate else None
                if (
                    latest_robustness is None
                    or not is_same_candidate
                    or rob_status == RobustnessStatus.NOT_TESTED
                ) and rob_status not in (
                    RobustnessStatus.FRAGILE,
                    RobustnessStatus.INCONCLUSIVE,
                    RobustnessStatus.INCOMPLETE_EVIDENCE,
                ):
                    return ResearchAllocation(
                        allocation_id=alloc_id,
                        action=ResearchAction.RUN_ROBUSTNESS,
                        selected_hypothesis_id=latest_exp.hypothesis_id,
                        selected_branch_id=latest_exp.experiment_id,
                        candidate_id=latest_exp.candidate.candidate_id,
                        objective=(
                            "Conduct multi-configuration decay and neutralization "
                            f"robustness evaluation for '{latest_exp.expression}'"
                        ),
                        rationale=(
                            "Alpha passed base evaluation; multi-evidence "
                            "robustness required before promotion."
                        ),
                        priority=9,
                        expected_value=0.90,
                        expected_information_gain=0.85,
                        estimated_cost=1.0,
                    )

                # Check Portfolio fit
                if latest_robustness.status == RobustnessStatus.ROBUST:
                    if latest_portfolio is None:
                        return ResearchAllocation(
                            allocation_id=alloc_id,
                            action=ResearchAction.RUN_PORTFOLIO_TEST,
                            selected_hypothesis_id=latest_exp.hypothesis_id,
                            selected_branch_id=latest_exp.experiment_id,
                            candidate_id=latest_exp.candidate.candidate_id,
                            objective=(
                                "Evaluate structural novelty and portfolio fit "
                                f"for robust alpha '{latest_exp.expression}'"
                            ),
                            rationale=(
                                "Robustness test passed; verifying portfolio "
                                "novelty before final promotion."
                            ),
                            priority=9,
                            expected_value=0.92,
                            expected_information_gain=0.80,
                            estimated_cost=1.0,
                        )
                    if latest_portfolio.is_structurally_novel:
                        return ResearchAllocation(
                            allocation_id=alloc_id,
                            action=ResearchAction.PROMOTE_ALPHA,
                            selected_hypothesis_id=latest_exp.hypothesis_id,
                            selected_branch_id=latest_exp.experiment_id,
                            candidate_id=latest_exp.candidate.candidate_id,
                            objective=(
                                f"Promote certified alpha '{latest_exp.expression}' "
                                "to submission preflight"
                            ),
                            rationale=(
                                "All quality, robustness, and portfolio novelty "
                                "gates successfully validated."
                            ),
                            priority=10,
                            expected_value=0.98,
                            expected_information_gain=0.10,
                            estimated_cost=0.0,
                        )

        # Check if active or preferred theme has stalled (Adaptive Theme Pivot)
        current_theme_key = None
        if preferred_theme:
            current_theme_key = str(preferred_theme).strip().upper()
        elif hypotheses:
            latest_h = hypotheses[-1]
            current_theme_key = str(
                getattr(latest_h, "theme", "") or getattr(latest_h, "title", "")
            ).upper()
            if not current_theme_key and getattr(latest_h, "tags", []):
                current_theme_key = str(latest_h.tags[0]).upper()

        current_theme_normalized = {
            "PRICE_VOLUME_REVERSION": "PRICE_MOMENTUM_REVERSAL",
            "PRICE_MOMENTUM_REVERSAL": "PRICE_MOMENTUM_REVERSAL",
            "FUNDAMENTAL_QUALITY": "QUALITY_PROFITABILITY",
            "QUALITY_PROFITABILITY": "QUALITY_PROFITABILITY",
            "SHORT_INTEREST": "VOLATILITY_RISK",
            "VOLATILITY_RISK": "VOLATILITY_RISK",
        }.get(current_theme_key or "", current_theme_key)

        theme_stalled = False
        if current_theme_normalized:
            theme_stalled = self.should_pivot_theme(
                current_theme_normalized, experiments, hypotheses
            )

        # 3. Evaluate and rank existing hypotheses
        # If a fresh packet is provided (e.g. from research_agent during NEW_HYPOTHESIS),
        # prioritize exploring the new packet over continuing old existing hypotheses.
        is_fresh_packet_exploration = False
        if packet is not None and getattr(packet, "packet_id", None):
            known_packet_ids = {
                getattr(h, "packet_id", None)
                for h in hypotheses
                if getattr(h, "packet_id", None)
            }
            if packet.packet_id not in known_packet_ids:
                is_fresh_packet_exploration = True

        per_hyp_limit = goal.max_experiments_per_hypothesis
        scorecards = self.evaluate_hypotheses(hypotheses, experiments, per_hyp_limit)

        # Filter actionable scorecards. If theme is stalled, do not continue in the stalled theme!
        actionable_cards = (
            [c for c in scorecards if not c.is_exhausted and not c.is_abandoned]
            if (not is_fresh_packet_exploration and not theme_stalled)
            else []
        )

        # 4. If no active hypothesis remains, discover and explore new opportunity
        active_hyp_count = len(
            [
                h
                for h in hypotheses
                if getattr(h, "status", None)
                in (HypothesisStatus.ACTIVE, HypothesisStatus.PROPOSED)
            ]
        )
        if not actionable_cards:
            if is_fresh_packet_exploration or (
                self.budget.can_create_hypothesis()
                and active_hyp_count < goal.max_hypotheses
            ):
                ranked_opps = self.opportunity_engine.discover_and_rank(
                    cartography=self.memory.cartography,
                    memory=self.memory,
                    portfolio=latest_portfolio,
                    catalog=catalog,
                )
                target_theme_source = preferred_theme or (
                    getattr(packet, "theme", None) if packet else None
                )
                if target_theme_source and (
                    not theme_stalled
                    or is_fresh_packet_exploration
                ):
                    preferred_key = str(target_theme_source).strip().upper()
                    preferred_key = {
                        "PRICE_VOLUME_REVERSION": "PRICE_MOMENTUM_REVERSAL",
                        "PRICE_MOMENTUM_REVERSAL": "PRICE_MOMENTUM_REVERSAL",
                        "FUNDAMENTAL_QUALITY": "QUALITY_PROFITABILITY",
                        "QUALITY_PROFITABILITY": "QUALITY_PROFITABILITY",
                        "SHORT_INTEREST": "VOLATILITY_RISK",
                        "VOLATILITY_RISK": "VOLATILITY_RISK",
                    }.get(preferred_key, preferred_key)
                    themed_opps = [
                        opportunity
                        for opportunity in ranked_opps
                        if opportunity.theme.value == preferred_key
                    ]
                    if themed_opps:
                        ranked_opps = themed_opps
                    elif is_fresh_packet_exploration and packet is not None:
                        try:
                            packet_theme = FactorTheme(preferred_key)
                        except ValueError:
                            ranked_opps = []
                        else:
                            packet_title = (
                                getattr(packet, "title", None)
                                or getattr(packet, "hypothesis", None)
                                or "Research packet allocation"
                            )
                            ranked_opps = [
                                ResearchOpportunity(
                                    theme=packet_theme,
                                    title=str(packet_title)[:512],
                                    economic_rationale=(
                                        getattr(packet, "mechanism", None)
                                        or getattr(packet, "hypothesis", None)
                                        or "Packet-derived research hypothesis."
                                    ),
                                    target_categories=list(
                                        getattr(packet, "target_categories", [])
                                    ),
                                    target_keywords=list(
                                        getattr(packet, "target_field_keywords", [])
                                    ),
                                    expected_value=0.5,
                                    expected_information_gain=0.5,
                                    score=0.5,
                                )
                            ]
                elif theme_stalled and current_theme_normalized:
                    logger.info(
                        "Adaptive Theme Pivot: Theme '%s' stalled with repeated structural failures. Rotating to fresh theme.",
                        current_theme_normalized,
                    )
                    # Exclude the stalled theme from opportunities to ensure true diversification
                    diversified_opps = [
                        opportunity
                        for opportunity in ranked_opps
                        if opportunity.theme.value != current_theme_normalized
                    ]
                    if diversified_opps:
                        ranked_opps = diversified_opps
                top_opp = ranked_opps[0] if ranked_opps else None
                top_opp_id = top_opp.opportunity_id if top_opp else None
                top_theme = (
                    top_opp.theme.value if top_opp else "PRICE_MOMENTUM_REVERSAL"
                )
                theme_title = top_opp.title if top_opp else "Factor Research"
                exp_val = top_opp.expected_value if top_opp else 0.75
                info_gain = top_opp.expected_information_gain if top_opp else 0.90
                score_val = top_opp.score if top_opp else 0.80

                opp_metadata: dict[str, Any] = (
                    top_opp.model_dump(mode="json") if top_opp else {}
                )
                if packet is not None:
                    pkt_title = getattr(packet, "title", None) or getattr(
                        packet, "hypothesis", None
                    )
                    if pkt_title:
                        theme_title = str(pkt_title)[:80]
                    if getattr(packet, "packet_id", None):
                        opp_metadata["packet_id"] = packet.packet_id
                    if getattr(packet, "title", None):
                        opp_metadata["title"] = packet.title
                    if getattr(packet, "hypothesis", None):
                        opp_metadata["hypothesis"] = packet.hypothesis

                    # ADR-130 / ADR-137: Dynamic Opportunity Enrichment with packet categories & keywords
                    pkt_cats = getattr(packet, "target_categories", None)
                    pkt_kws = getattr(packet, "target_field_keywords", None)
                    pkt_theme_explicit = bool(getattr(packet, "theme", None))
                    if top_opp is not None:
                        opp_updates: dict[str, Any] = {}
                        if pkt_cats:
                            combined_cats = (
                                list(dict.fromkeys(list(pkt_cats)))
                                if pkt_theme_explicit
                                else list(dict.fromkeys(list(pkt_cats) + list(top_opp.target_categories)))
                            )
                            opp_updates["target_categories"] = combined_cats
                        if pkt_kws:
                            combined_kws = (
                                list(dict.fromkeys(list(pkt_kws)))
                                if pkt_theme_explicit
                                else list(dict.fromkeys(list(pkt_kws) + list(top_opp.target_keywords)))
                            )
                            opp_updates["target_keywords"] = combined_kws
                        if opp_updates:
                            top_opp = top_opp.model_copy(update=opp_updates)
                            opp_metadata.update(opp_updates)

                return ResearchAllocation(
                    allocation_id=alloc_id,
                    action=ResearchAction.EXPLORE_NEW_HYPOTHESIS,
                    selected_opportunity_id=top_opp_id,
                    selected_theme=top_theme,
                    objective=f"Explore fresh research opportunity in {theme_title}",
                    rationale=(
                        f"Discovered top-ranked opportunity {top_theme} (score: "
                        f"{score_val:.2f}) from factor cartography."
                    ),
                    priority=7,
                    expected_value=exp_val,
                    expected_information_gain=info_gain,
                    estimated_cost=1.0,
                    metadata=opp_metadata,
                )

            return ResearchAllocation(
                allocation_id=alloc_id,
                action=ResearchAction.TERMINATE,
                objective=(
                    "Terminate research: no viable active hypotheses "
                    "or remaining hypothesis capacity."
                ),
                rationale="All tested research directions reached failure limit.",
                priority=10,
                expected_value=0.0,
                expected_information_gain=0.0,
                estimated_cost=0.0,
            )

        best_card = actionable_cards[0]
        selected_hyp = next(
            h for h in hypotheses if h.hypothesis_id == best_card.hypothesis_id
        )
        hyp_exps = [
            e for e in experiments if e.hypothesis_id == best_card.hypothesis_id
        ]

        # 5. If best hypothesis has promising leaf branch, deepen it
        if best_card.is_promising and hyp_exps:
            best_leaf = max(
                hyp_exps,
                key=lambda e: (
                    e.metrics.get("sharpe", 0.0)
                    - 0.5 * (1.0 if e.metrics.get("turnover", 0.0) > 0.70 else 0.0)
                ),
            )
            return ResearchAllocation(
                allocation_id=alloc_id,
                action=ResearchAction.DEEPEN_PROMISING_BRANCH,
                selected_hypothesis_id=selected_hyp.hypothesis_id,
                selected_branch_id=best_leaf.experiment_id,
                candidate_id=best_leaf.candidate.candidate_id,
                objective=(
                    f"Deepen promising branch for '{selected_hyp.statement[:45]}' "
                    f"from parent experiment '{best_leaf.expression}'"
                ),
                rationale=(
                    f"Observed peak Sharpe {best_card.best_sharpe:.2f} shows signal. "
                    "Refining expression parameters and structure."
                ),
                priority=8,
                expected_value=0.85,
                expected_information_gain=0.75,
                estimated_cost=1.0,
            )

        # 6. If best hypothesis is fresh (0 experiments) or active
        return ResearchAllocation(
            allocation_id=alloc_id,
            action=ResearchAction.CONTINUE,
            selected_hypothesis_id=selected_hyp.hypothesis_id,
            selected_branch_id=hyp_exps[-1].experiment_id if hyp_exps else None,
            objective=(
                f"Execute next experiment for hypothesis: "
                f"'{selected_hyp.statement[:60]}'"
            ),
            rationale=(
                f"Hypothesis active with {best_card.experiments_count} experiments "
                f"and {best_card.remaining_hypothesis_budget} budget remaining."
            ),
            priority=7,
            expected_value=0.70,
            expected_information_gain=0.60,
            estimated_cost=1.0,
        )


PRICE_VOLUME_FIELDS: set[str] = {
    "close",
    "open",
    "high",
    "low",
    "volume",
    "vwap",
    "returns",
    "adv20",
    "turnover",
    "volume_usd",
}


def enforce_non_price_field_quota(
    fields: Sequence[Any],
    sample_size: int | None = None,
    min_ratio: float = 0.50,
) -> list[Any]:
    """Enforce that at least min_ratio (default 50%) of selected fields are outside Price/Volume.

    Accepts fields as strings or objects with a 'name' or 'id' attribute.
    """

    def _field_name(f: Any) -> str:
        if isinstance(f, str):
            return f
        if hasattr(f, "name") and isinstance(f.name, str):
            return f.name
        if hasattr(f, "id") and isinstance(f.id, str):
            return f.id
        if isinstance(f, dict):
            return str(f.get("name") or f.get("id") or "")
        return str(f)

    price_fields = []
    non_price_fields = []

    for f in fields:
        fname = _field_name(f).lower().strip()
        if fname in PRICE_VOLUME_FIELDS:
            price_fields.append(f)
        else:
            non_price_fields.append(f)

    target_size = sample_size if sample_size is not None else len(fields)
    min_non_price = math.ceil(target_size * min_ratio)

    chosen_non_price = (
        non_price_fields[:min_non_price]
        if len(non_price_fields) >= min_non_price
        else non_price_fields
    )
    remaining_needed = target_size - len(chosen_non_price)

    chosen_price = price_fields[:remaining_needed]
    result = list(chosen_non_price) + list(chosen_price)

    if len(result) < target_size:
        leftover_non_price = non_price_fields[len(chosen_non_price) :]
        result.extend(leftover_non_price[: target_size - len(result)])

    return result


class ThemeSelector:
    """Selects the next research FactorTheme using Round-Robin or Multi-Armed Bandit (MAB)."""

    DEFAULT_THEME_CYCLE: list[FactorTheme] = [
        FactorTheme.ANALYST_SENTIMENT,
        FactorTheme.QUALITY_PROFITABILITY,
        FactorTheme.VOLATILITY_RISK,
        FactorTheme.FUNDAMENTAL_VALUATION,
        FactorTheme.MACRO_CROSS_ASSET,
        FactorTheme.VOLUME_LIQUIDITY,
        FactorTheme.PRICE_MOMENTUM_REVERSAL,
    ]

    def __init__(
        self,
        strategy: str = "round_robin",
        themes: list[FactorTheme] | None = None,
        exploration_constant: float = 1.414,
    ) -> None:
        self.strategy = strategy.lower()
        self.themes = themes or list(self.DEFAULT_THEME_CYCLE)
        self.exploration_constant = exploration_constant

    def select_next_theme(
        self,
        cartography: FactorCartography | None = None,
        iteration_index: int | str | None = None,
    ) -> FactorTheme:
        """Select next theme based on configured strategy."""
        if not self.themes:
            return FactorTheme.PRICE_MOMENTUM_REVERSAL

        idx_num = 0
        if iteration_index is not None:
            if isinstance(iteration_index, int):
                idx_num = iteration_index
            elif isinstance(iteration_index, str):
                if "-" in iteration_index and iteration_index.split("-")[-1].isdigit():
                    idx_num = int(iteration_index.split("-")[-1])
                elif iteration_index.isdigit():
                    idx_num = int(iteration_index)
                else:
                    import hashlib

                    idx_num = int(
                        hashlib.md5(iteration_index.encode()).hexdigest()[:6], 16
                    )

        if self.strategy == "round_robin" or cartography is None:
            idx = idx_num % len(self.themes)
            return self.themes[idx]

        # Multi-Armed Bandit (UCB1)
        total_trials = sum(cartography.get_experiment_count(t) for t in self.themes)
        unexplored = [
            t for t in self.themes if cartography.get_experiment_count(t) == 0
        ]
        if unexplored:
            idx = idx_num % len(unexplored)
            return unexplored[idx]

        best_theme = self.themes[0]
        best_score = -float("inf")
        log_total = math.log(max(1, total_trials))

        for theme in self.themes:
            n_t = max(1, cartography.get_experiment_count(theme))
            success_rate = 1.0 - cartography.get_failure_rate(theme)
            saturation = cartography.get_theme_saturation_score(theme)
            avg_reward = max(0.0, success_rate - saturation)
            exploration = self.exploration_constant * math.sqrt(log_total / n_t)
            score = avg_reward + exploration
            if score > best_score:
                best_score = score
                best_theme = theme

        return best_theme
