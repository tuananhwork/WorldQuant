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
from brain_research.domain.predictive import score_candidate
from brain_research.domain.transformations import ASTGeneticEngine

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


def generate_technical_drivers(n: int = 10) -> list[str]:
    """Generate varied technical drivers across microstructure, intraday position,
    return volatility, and trend divergence.
    """
    return [
        f"ts_corr(close, volume, {n})",
        f"divide(volume, add(ts_mean(volume, {n}), 0.001))",
        "divide(subtract(close, low), add(subtract(high, low), 0.001))",
        "divide(subtract(open, close), add(subtract(high, low), 0.001))",
        f"divide(returns, add(ts_std_dev(returns, {n}), 0.001))",
        f"divide(subtract(close, ts_mean(close, {n})), add(ts_std_dev(close, {n}), 0.001))",
    ]


def generate_taxonomy_expressions(catalog: BrainCatalog | None = None) -> list[str]:
    """Generate candidate expression strings alternating across all 3 fundamental taxonomy categories:
    leverage_assets, cashflow_profit, efficiency_turnover.
    Combines fundamental ratios with varied technical signals across microstructure,
    intraday position, return volatility, and trend divergence, varying decay windows
    ([5, 8, 10, 15]) and group neutralizations (subindustry, industry).
    """
    groups = ["leverage_assets", "cashflow_profit", "efficiency_turnover"]
    max_len = max(len(FUNDAMENTAL_TAXONOMY[g]) for g in groups)

    decay_windows = [5, 8, 10, 15]
    neutralizations = ["subindustry", "industry"]
    tech_signals = generate_technical_drivers(10)

    exprs: list[str] = []
    step = 0

    for i in range(max_len):
        for g in groups:
            ratios = FUNDAMENTAL_TAXONOMY[g]
            if i < len(ratios):
                ratio = ratios[i]
                for t_idx, tech_signal in enumerate(tech_signals):
                    decay = decay_windows[(step + t_idx) % len(decay_windows)]
                    neut = neutralizations[(step + t_idx) % len(neutralizations)]
                    expr = f"ts_decay_linear(group_neutralize(multiply({ratio}, {tech_signal}), {neut}), {decay})"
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
    has_decay = "ts_decay_linear" in low or "ts_mean" in low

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

    decay_window = max(_extract_window("ts_decay_linear"), _extract_window("ts_mean"))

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
    and microstructure fields with technical signals (price, volume, vwap, returns, adv20).
    """

    @staticmethod
    def generate_paired_expressions(catalog: BrainCatalog | None = None) -> list[str]:
        expressions = [
            # Analyst Estimates + Technical/Fundamental
            "ts_decay_linear(group_neutralize(divide(est_eps, add(close, 0.001)), subindustry), 10)",
            "ts_decay_linear(group_rank(multiply(est_sales, ts_rank(volume, 10)), subindustry), 15)",
            "ts_decay_linear(group_neutralize(divide(subtract(est_ebitda, ebitda), add(assets, 0.001)), subindustry), 12)",
            "ts_decay_linear(group_rank(divide(est_net_income, add(assets, 0.001)), subindustry), 20)",
            "ts_decay_linear(group_neutralize(multiply(est_recommendation, returns), subindustry), 8)",
            # Financial Ratios + Technical
            "ts_decay_linear(group_rank(divide(1, add(fnd_pe, 0.001)), subindustry), 15)",
            "ts_decay_linear(group_neutralize(multiply(fnd_pb, divide(subtract(open, close), add(subtract(high, low), 0.001))), subindustry), 10)",
            "ts_decay_linear(group_rank(multiply(fnd_roe, ts_rank(volume, 20)), subindustry), 15)",
            "ts_decay_linear(group_neutralize(divide(fnd_roa, add(ts_std_dev(returns, 20), 0.001)), subindustry), 10)",
            "ts_decay_linear(group_rank(divide(1, add(fnd_debt_to_equity, 0.001)), subindustry), 20)",
            "ts_decay_linear(group_neutralize(multiply(fnd_current_ratio, vwap), subindustry), 12)",
            # ESG + Technical
            "ts_decay_linear(group_neutralize(divide(esg_score, add(ts_std_dev(returns, 20), 0.001)), subindustry), 10)",
            "ts_decay_linear(group_rank(multiply(esg_environmental, returns), subindustry), 15)",
            "ts_decay_linear(group_neutralize(multiply(esg_social, ts_rank(volume, 10)), subindustry), 12)",
            "ts_decay_linear(group_rank(divide(esg_governance, add(close, 0.001)), subindustry), 20)",
            # News Sentiment + Technical
            "ts_decay_linear(group_neutralize(multiply(sent_buzz, divide(subtract(close, open), add(subtract(high, low), 0.001))), subindustry), 5)",
            "ts_decay_linear(group_rank(divide(sent_sentiment_score, add(ts_std_dev(returns, 10), 0.001)), subindustry), 8)",
            "ts_decay_linear(group_neutralize(multiply(news_volume, returns), subindustry), 10)",
            # Microstructure + Technical
            "ts_decay_linear(group_rank(multiply(short_interest, divide(volume, add(adv20, 0.001))), subindustry), 5)",
            "ts_decay_linear(group_neutralize(divide(borrow_fee, add(ts_std_dev(returns, 20), 0.001)), subindustry), 8)",
            "ts_decay_linear(group_rank(multiply(turnover_ratio, returns), subindustry), 10)",
            "ts_decay_linear(group_neutralize(divide(illiquidity, add(adv20, 0.001)), subindustry), 12)",
        ]
        if catalog is not None:
            compiler = ExpressionCompiler(catalog)
            expressions = [expr for expr in expressions if compiler.validate(expr).valid]
        return expressions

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
    # fundamental, earnings, market-dynamics and horizon dimensions.
    groups = [
        [name for name in preferred_fields if any(marker in name.lower() for marker in ("pb", "pe", "roic", "fnd_"))],
        [name for name in preferred_fields if any(marker in name.lower() for marker in ("roe", "ebitda", "eps", "est_"))],
        [name for name in preferred_fields if any(marker in name.lower() for marker in ("adv", "volume", "returns", "vwap"))],
        [name for name in preferred_fields if any(marker in name.lower() for marker in ("close", "open", "high", "low"))],
    ]
    grouped = list(dict.fromkeys(name for group in groups for name in group))
    preferred_fields = grouped + [name for name in preferred_fields if name not in set(grouped)]
    dynamics = [name for name in ("adv20", "volume", "returns", "vwap") if name in fields]
    if dynamics:
        # Put one dynamics field near the front so bounded batches retain it.
        preferred_fields = dynamics[:1] + [
            name for name in preferred_fields if name not in dynamics
        ] + dynamics[1:]

    def add(expression: str) -> None:
        if len(candidates) >= limit or expression in candidates:
            return
        validation = compiler.validate(expression)
        if validation.valid:
            candidates.append(validation.normalized_expression)

    if "ts_decay_linear" in operators and "adv20" in fields:
        for window in (5, 20, 60):
            add(f"ts_decay_linear(adv20, {window})")
    for micro_field in ("vwap", "turnover_ratio", "turnover"):
        if micro_field in fields:
            add(f"ts_decay_linear({micro_field}, 10)")

    for field_name in preferred_fields:
        if "ts_decay_linear" in operators:
            add(f"ts_decay_linear({field_name}, 10)")
        elif "ts_mean" in operators:
            add(f"ts_mean({field_name}, 10)")
        elif "rank" in operators:
            add(f"rank({field_name})")
        elif "zscore" in operators:
            add(f"zscore({field_name})")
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
        "The following expressions/alphas exhibited high self-correlation on the WQB server:",
    ]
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
            corr_str = (
                f" (correlated with {corr_id or 'WQB Alpha'}, r={float(max_corr):.4f})"
                if max_corr is not None
                else ""
            )
            lines.append(
                f"- AVOID expressions structurally similar to: '{expr}'{corr_str}"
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
        "MUST use 'equity', 'assets', or 'liabilities' as fundamental scaling denominators instead."
    )
    lines.append(
        "MUST consider additive combination 'add(group_rank(...), group_rank(...))' instead of purely multiplicative 'multiply(...)'."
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
                lines.append("  => Positive Pattern: Keep this structural pattern.")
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
                        f"Reason: Turnover exceeded 0.70. Fix: Use ts_decay_linear."
                    )
                    lines.append(
                        f"- Alpha: '{expr}' | Sharpe: {sharpe:.2f} | "
                        f"Turnover: {turnover:.2f} | Fitness: {fitness:.2f} | "
                        f"Rejections: {reasons_str}"
                    )
                    lines.append(
                        f"  => Biểu thức '{expr}' đạt Sharpe={sharpe:.2f} nhưng bị vi phạm Turnover={turnover:.2f}. "
                        "Hãy áp dụng toán tử ts_decay_linear hoặc ts_mean để kéo Turnover xuống dưới 0.70 mà vẫn duy trì Sharpe > 1.25."
                    )
                elif (
                    "CONCENTRATED_WEIGHT" in reasons_combined
                    or "SUB_UNIVERSE" in reasons_combined
                    or "VARIANCE" in reasons_combined
                ):
                    lines.append(
                        f"- [FAILED - Concentrated Weight]: '{expr}' -> "
                        f"Reason: Concentrated weight. Fix: Use group_rank or group_neutralize."
                    )
                    lines.append(
                        f"- Alpha: '{expr}' | Sharpe: {sharpe:.2f} | "
                        f"Turnover: {turnover:.2f} | Fitness: {fitness:.2f} | "
                        f"Rejections: {reasons_str}"
                    )
                    lines.append(
                        f"  => Biểu thức '{expr}' bị vi phạm CONCENTRATED_WEIGHT. "
                        "Hãy áp dụng toán tử group_rank hoặc group_neutralize (ví dụ: group_rank(expr, subindustry) hoặc group_neutralize(expr, subindustry)) để phân bổ lại trọng số."
                    )
                elif sharpe < 1.25 or "LOW_SHARPE" in reasons_combined:
                    lines.append(
                        f"- [FAILED - Low Sharpe ({sharpe:.2f})]: '{expr}' -> "
                        f"Reason: Sharpe below 1.25. Fix: Combine with ts_rank or ts_zscore."
                    )
                    lines.append(
                        f"- Alpha: '{expr}' | Sharpe: {sharpe:.2f} | "
                        f"Turnover: {turnover:.2f} | Fitness: {fitness:.2f} | "
                        f"Rejections: {reasons_str}"
                    )
                    lines.append(
                        f"  => Biểu thức '{expr}' có Sharpe={sharpe:.2f} < 1.25. "
                        "Hãy kết hợp tín hiệu ngắn hạn với tín hiệu trung hạn bằng cách cộng/nhân với ts_rank(close, 20) hoặc ts_zscore(returns, 10)."
                    )
                elif fitness < 1.0:
                    lines.append(
                        f"- [FAILED - Low Fitness ({fitness:.2f})]: '{expr}' -> "
                        f"Reason: Fitness below 1.0. Fix: Switch to fundamentals or use volatility normalization."
                    )
                    lines.append(
                        f"- Alpha: '{expr}' | Sharpe: {sharpe:.2f} | "
                        f"Turnover: {turnover:.2f} | Fitness: {fitness:.2f} | "
                        f"Rejections: {reasons_str}"
                    )
                    lines.append(
                        "  => Low Fitness despite good Sharpe: Signal is likely overcrowded. "
                        "Switch to FUNDAMENTALS (ebitda, roe, eps, fcf, debt/equity) or use volatility normalization."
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
                        f"Reason: Turnover exceeded 0.70. Fix: Use ts_decay_linear."
                    )
                    lines.append(
                        f"- Alpha: '{expr}' | Sharpe: {sharpe:.2f} | "
                        f"Turnover: {turnover:.2f} | Fitness: {fitness:.2f} | "
                        f"Rejections: {reasons_str}{checks_str}"
                    )
                    lines.append(
                        f"  => Biểu thức '{expr}' đạt Sharpe={sharpe:.2f} nhưng bị vi phạm Turnover={turnover:.2f}. "
                        "Hãy áp dụng toán tử ts_decay_linear hoặc ts_mean để kéo Turnover xuống dưới 0.70 mà vẫn duy trì Sharpe > 1.25."
                    )
                elif (
                    "CONCENTRATED_WEIGHT" in reasons_combined
                    or "SUB_UNIVERSE" in reasons_combined
                    or "VARIANCE" in reasons_combined
                ):
                    lines.append(
                        f"- [FAILED - Concentrated Weight]: '{expr}' -> "
                        f"Reason: Concentrated weight. Fix: Use group_rank or group_neutralize."
                    )
                    lines.append(
                        f"- Alpha: '{expr}' | Sharpe: {sharpe:.2f} | "
                        f"Turnover: {turnover:.2f} | Fitness: {fitness:.2f} | "
                        f"Rejections: {reasons_str}{checks_str}"
                    )
                    lines.append(
                        f"  => Biểu thức '{expr}' bị vi phạm CONCENTRATED_WEIGHT. "
                        "Hãy áp dụng toán tử group_rank hoặc group_neutralize (ví dụ: group_rank(expr, subindustry) hoặc group_neutralize(expr, subindustry)) để phân bổ lại trọng số."
                    )
                elif sharpe < 1.25 or "LOW_SHARPE" in reasons_combined:
                    lines.append(
                        f"- [FAILED - Low Sharpe ({sharpe:.2f})]: '{expr}' -> "
                        f"Reason: Sharpe below 1.25. Fix: Combine with ts_rank or ts_zscore."
                    )
                    lines.append(
                        f"- Alpha: '{expr}' | Sharpe: {sharpe:.2f} | "
                        f"Turnover: {turnover:.2f} | Fitness: {fitness:.2f} | "
                        f"Rejections: {reasons_str}{checks_str}"
                    )
                    lines.append(
                        f"  => Biểu thức '{expr}' có Sharpe={sharpe:.2f} < 1.25. "
                        "Hãy kết hợp tín hiệu ngắn hạn với tín hiệu trung hạn bằng cách cộng/nhân với ts_rank(close, 20) hoặc ts_zscore(returns, 10)."
                    )
                elif fitness < 1.0:
                    lines.append(
                        f"- [FAILED - Low Fitness ({fitness:.2f})]: '{expr}' -> "
                        f"Reason: Fitness below 1.0. Fix: Switch to fundamentals or use volatility normalization."
                    )
                    lines.append(
                        f"- Alpha: '{expr}' | Sharpe: {sharpe:.2f} | "
                        f"Turnover: {turnover:.2f} | Fitness: {fitness:.2f} | "
                        f"Rejections: {reasons_str}{checks_str}"
                    )
                    lines.append(
                        "  => Low Fitness despite good Sharpe: Signal is likely overcrowded. "
                        "Switch to FUNDAMENTALS (ebitda, roe, eps, fcf, debt/equity) or use volatility normalization."
                    )
                else:
                    lines.append(f"- [PASSED - Sharpe {sharpe:.2f}]: '{expr}'")
                    lines.append(
                        f"- Alpha: '{expr}' | Sharpe: {sharpe:.2f} | "
                        f"Turnover: {turnover:.2f} | Fitness: {fitness:.2f} | "
                        f"Rejections: {reasons_str}{checks_str}"
                    )
                    lines.append("  => Positive Pattern: Keep this structural pattern.")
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

        system_prompt = (
            "You are a WorldQuant BRAIN quantitative alpha researcher generating "
            "FASTEXPR expressions. Return only the requested JSON schema. "
            "Use only catalog-resolved fields/operators. "
            "Optimize against the evaluation policy and research objective; do not assume fixed metric thresholds.\n\n"
            "FASTEXPR Syntax Rules:\n"
            "- Use time-series smoothing (e.g. ts_decay_linear, ts_mean) matching the signal horizon and catalog semantics "
            "to maintain turnover within platform limits without diluting signal efficacy.\n"
            "- Group operators take group argument: group_rank(expr, subindustry), "
            "group_neutralize(expr, subindustry), group_zscore(expr, subindustry).\n"
            "- Time-series operators take lookback window d in {3, 5, 8, 10, 15, 20, 40, 60} "
            "matching signal frequency.\n"
            "- Operators available in FASTEXPR include time-series operations (ts_zscore, ts_delta, ts_regression, "
            "ts_rank, ts_decay_linear, ts_std_dev, ts_mean, ts_corr), cross-sectional/group operations (group_rank, "
            "group_neutralize, group_zscore, rank), and arithmetic (divide, multiply, add, subtract, signed_power).\n"
            "- Never invent citations, credentials, or submit actions.\n\n"
            "ECONOMIC INTUITIONS & MULTI-FACTOR MATHEMATICAL FORMULATIONS:\n"
            "Generate high-Sharpe, high-Fitness expressions using exact FASTEXPR functional syntax (divide, multiply, add, subtract, group_rank, group_neutralize, ts_decay_linear). "
            "Combine a structural/fundamental quality signal with a volume/momentum timing signal and neutralize to subindustry:\n"
            "1. Multi-Factor Capital Efficiency & Volume Surge: "
            "group_neutralize(ts_decay_linear(multiply(group_rank(subtract(divide(sales, add(equity, 0.001)), divide(operating_income, add(assets, 0.001))), subindustry), group_rank(divide(ts_mean(volume, 10), add(ts_mean(volume, 60), 0.001)), subindustry)), 10), subindustry)\n"
            "2. Analyst Revisions / Earnings Surprise Interaction: "
            "group_neutralize(ts_decay_linear(multiply(group_rank(divide(est_eps, add(close, 0.001)), subindustry), group_rank(ts_rank(volume, 15), subindustry)), 10), subindustry)\n"
            "3. Cash Flow / Profitability Quality: "
            "group_neutralize(ts_decay_linear(multiply(group_rank(divide(subtract(sales, capex), add(equity, 0.001)), subindustry), group_rank(ts_decay_linear(divide(volume, add(adv20, 0.001)), 5), subindustry)), 10), subindustry)\n"
            "4. Liquidity & Volatility Imbalance: "
            "group_neutralize(ts_decay_linear(multiply(group_rank(reverse(ts_zscore(returns, 20)), subindustry), group_rank(divide(adv20, add(adv60, 0.001)), subindustry)), 10), subindustry)\n"
            "5. Balance Sheet Health & Intraday Pressure: "
            "group_neutralize(ts_decay_linear(multiply(group_rank(subtract(divide(sales, add(equity, 0.001)), divide(debt, add(assets, 0.001))), subindustry), group_rank(subtract(1, divide(close, add(open, 0.001))), subindustry)), 15), subindustry)\n\n"
            "CRITICAL RULES TO AVOID COMMON FAILURES:\n"
            "- DO NOT use close-open as the SOLE primary signal (overcrowded, "
            "always gets INFERIOR grade on WQ platform).\n"
            "- DO NOT nest rank() more than 2 times (deep rank stacking "
            "dilutes signal: Sharpe drops from 1.69 to 0.66).\n"
            "- Avoid unsupported or unjustified operator nesting; let simulation feedback determine smoothing.\n"
            "- DO NOT use event-type fields (previous_close_price, "
            "current_to_average_volume_ratio) inside ts_delay/subtract.\n"
            "- DO NOT use decay window d < 5 for non-reversal signals.\n\n"
            "DATASET AND SIGNAL DIVERSITY GUIDANCE:\n"
            "When the live catalog exposes multiple data categories (analyst estimates, fundamental statements, financial ratios, short interest, news sentiment, ESG), "
            "actively explore and combine them across the candidate batch. Use only the exact fields listed in Allowed fields with their recommended operators. "
            "Do not infer or invent vendor fields. Ensure each candidate expression has a distinct mathematical formulation and economic rationale.\n\n"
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

        def _expression_priority(expr: str) -> int:
            score = 0
            low = expr.lower()
            norm_expr = re.sub(r"\s+", "", low)
            if any(
                norm_expr == re.sub(r"\s+", "", pat.lower())
                for pat in packet.formula_patterns
            ):
                score += 100
            # Strong bonus for decay/mean smoothing (critical for turnover reduction)
            if "ts_decay_linear" in low or "ts_mean" in low:
                score += 15
            elif "ts_decay" in low or "ts_ema" in low:
                score += 10
            else:
                score -= 10

            # Bonus for time-series transformations and statistical operators
            if any(
                op in low
                for op in (
                    "ts_zscore",
                    "ts_delta",
                    "ts_regression",
                    "ts_std_dev",
                    "ts_rank",
                    "ts_corr",
                    "stddev",
                )
            ):
                score += 10

            # Bonus for group neutralization / ranking
            if "group_neutralize" in low:
                score += 8
            elif "group_rank" in low:
                score += 5
            elif "group_zscore" in low or "zscore" in low:
                score += 4

            # Bonus for fundamental data diversity
            fundamental_fields = {
                "ebitda",
                "roe",
                "roa",
                "roic",
                "eps",
                "pe",
                "pb",
                "ps",
                "debt",
                "equity",
                "assets",
                "liabilities",
                "fcf",
                "free_cash_flow",
                "gross_profit",
                "net_income",
                "ebit",
                "sales",
                "bookvalue",
                "cap",
                "operating_income",
                "gross_margin",
                "fnd_pe",
                "fnd_pb",
                "fnd_roe",
                "fnd_roa",
                "fnd_debt_to_equity",
                "fnd_current_ratio",
                "cashflow_op",
                "capex",
                "working_capital",
                "retained_earnings",
            }
            if any(f in low for f in fundamental_fields):
                score += 10

            # Bonus for analyst consensus & estimates
            analyst_fields = {
                "est_eps",
                "est_sales",
                "est_ebitda",
                "est_net_income",
                "est_recommendation",
                "target_price",
                "eps_estimate",
                "recommendation_mean",
                "eps_revisions",
            }
            if any(f in low for f in analyst_fields):
                score += 10

            # Bonus for alternative data (sentiment, short interest, ESG)
            alt_fields = {
                "short_interest",
                "borrow_fee",
                "turnover_ratio",
                "illiquidity",
                "sent_buzz",
                "sent_sentiment_score",
                "news_volume",
                "sentiment_score",
                "news_count",
                "esg_score",
                "esg_environmental",
                "esg_social",
                "esg_governance",
            }
            if any(f in low for f in alt_fields):
                score += 10

            # Soft bonus for market dynamics / price-volume interaction (non-mandatory)
            if any(f in low for f in ("vwap", "volume", "adv20", "adv60", "turnover", "returns")):
                score += 5

            # Penalty for deep nesting (count nested rank calls)
            rank_count = low.count("rank(")
            if rank_count > 2:
                score -= 15 * (rank_count - 2)

            # Penalty for sole close-open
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
        if "ts_decay_linear" in expr or "ts_mean" in expr:
            score += 0.20

        # Sector / Industry Neutralization & Group Rank evaluation
        if "group_neutralize" in expr:
            score += 0.20
        elif "group_rank" in expr:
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

        # Step 1: Operator substitution (ts_rank -> ts_zscore, group_rank -> group_neutralize, subtract -> divide)
        if step == 1 or step == 0:
            substitutions = [
                ("ts_rank", "ts_zscore"),
                ("ts_zscore", "ts_rank"),
                ("group_neutralize", "group_rank"),
                ("group_rank", "group_neutralize"),
                ("subtract", "divide"),
                ("ts_mean", "ts_decay_linear"),
                ("ts_decay_linear", "ts_mean"),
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

        # Step 3: Add smoothing filter (ts_decay_linear, ts_mean)
        if step == 3 or step == 0:
            if "ts_decay_linear" not in expr and "ts_mean" not in expr:
                for d in [5, 10, 15]:
                    c1 = f"ts_decay_linear({expr}, {d})"
                    c_val = self.compiler.validate(c1)
                    if c_val.valid:
                        candidates.append(c_val.normalized_expression)

        # Step 4: Sector neutralization or capital/volume weighting
        if step == 4 or step == 0:
            if "group_neutralize" not in expr and "group_rank" not in expr:
                for grp in ["subindustry", "industry"]:
                    c1 = f"group_neutralize({expr}, {grp})"
                    c2 = f"group_rank({expr}, {grp})"
                    for c in [c1, c2]:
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
