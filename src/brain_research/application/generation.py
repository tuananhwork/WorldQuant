"""Structured hypothesis and expression generation behind typed boundaries."""

from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timezone
from typing import Any

from pydantic import Field

from brain_research.application.llm import OpenAICompatibleClient
from brain_research.domain.alpha import BrainCatalog, ExpressionCompiler
from brain_research.domain.models import (
    AlphaCandidate,
    CandidateExperiment,
    ResearchPacket,
    StrictModel,
)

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


def generate_taxonomy_expressions() -> list[str]:
    """Generate candidate expression strings alternating across all 3 fundamental taxonomy categories:
    leverage_assets, cashflow_profit, efficiency_turnover.
    Combines taxonomy ratios with short-term price dispersion signals:
    divide(subtract(open, close), add(subtract(high, low), 0.001))
    """
    price_signal = "divide(subtract(open, close), add(subtract(high, low), 0.001))"
    exprs: list[str] = []
    groups = ["leverage_assets", "cashflow_profit", "efficiency_turnover"]
    max_len = max(len(FUNDAMENTAL_TAXONOMY[g]) for g in groups)

    for i in range(max_len):
        for g in groups:
            ratios = FUNDAMENTAL_TAXONOMY[g]
            if i < len(ratios):
                ratio = ratios[i]
                expr = f"ts_decay_linear(group_neutralize(multiply({ratio}, {price_signal}), subindustry), 10)"
                exprs.append(expr)
    return exprs


def estimate_turnover_risk(expression: str) -> str:
    """Estimate turnover risk from expression structure. Returns LOW/MEDIUM/HIGH."""
    low = expression.lower()
    has_decay = "ts_decay_linear" in low or "ts_mean" in low

    # Extract decay window if present
    decay_window = 0
    import re as _re

    decay_match = _re.search(r"ts_decay_linear([^,]+,s*(d+))", low)
    if decay_match:
        decay_window = int(decay_match.group(1))
    mean_match = _re.search(r"ts_mean([^,]+,s*(d+))", low)
    if mean_match:
        decay_window = max(decay_window, int(mean_match.group(1)))

    # High-frequency signals without smoothing
    raw_price_signals = any(
        p in low
        for p in ["close-open", "close - open", "open-close", "subtract(close,open)"]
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


FIELD_MAPPINGS: dict[str, str] = {
    "free_cash_flow": "fcf",
    "fcf": "free_cash_flow",
    "book_value": "bookvalue",
    "bookvalue": "book_value",
}

CORE_PROMPT_FIELDS: tuple[str, ...] = (
    # Price & Volume (essential)
    "close",
    "open",
    "high",
    "low",
    "volume",
    "vwap",
    "returns",
    "adv20",
    "turnover",
    # Group fields
    "subindustry",
    "sector",
    "industry",
    # Fundamental - Valuation
    "pe",
    "pb",
    "ps",
    "cap",
    "sharesout",
    "bookvalue",
    # Fundamental - Profitability
    "roe",
    "roa",
    "roic",
    "ebitda",
    "ebit",
    "eps",
    "gross_profit",
    "gross_margin",
    "operating_income",
    "net_income",
    "sales",
    # Fundamental - Balance Sheet
    "assets",
    "liabilities",
    "equity",
    "debt",
    "cash",
    "fcf",
    "interest_expense",
    "inventory",
    # Other
    "dividend",
    "split",
    "market",
)


def _select_prompt_fields(
    catalog: BrainCatalog | Any,
    packet: ResearchPacket,
    topic: str | None = None,
) -> list[str]:
    """Select a focused subset of catalog fields to minimize prompt tokens using topic clustering."""
    raw_field_names: Any = getattr(catalog, "field_names", set())
    if callable(raw_field_names):
        available = set(raw_field_names())
    elif isinstance(raw_field_names, (set, list, tuple, frozenset)):
        available = set(raw_field_names)
    else:
        available = set()

    selected: set[str] = set()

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
            ]
        ):
            candidate_topic = "analyst_sentiment"
        elif any(k in text for k in ["macro", "market", "sector", "industry", "beta"]):
            candidate_topic = "macro_market"

    from brain_research.domain.catalog_data import get_catalog_subset

    cluster_fields = get_catalog_subset(topic=candidate_topic, limit=50)
    for field in cluster_fields:
        if not available or field in available or topic is not None:
            selected.add(field)
        else:
            mapped = FIELD_MAPPINGS.get(field)
            if mapped and (not available or mapped in available):
                selected.add(mapped)

    for field in CORE_PROMPT_FIELDS:
        if field in available:
            selected.add(field)
        else:
            mapped = FIELD_MAPPINGS.get(field)
            if mapped and mapped in available:
                selected.add(mapped)

    claims_text = " ".join(c.text for c in packet.claims)
    pats_text = " ".join(packet.formula_patterns)
    packet_text = f"{packet.hypothesis} {pats_text} {claims_text}"
    tokens = re.findall(r"[A-Za-z_][A-Za-z0-9_]*", packet_text)
    for token in tokens:
        token_lower = token.lower()
        mapped = FIELD_MAPPINGS.get(token_lower, token_lower)
        if token_lower in available:
            selected.add(token_lower)
        elif mapped in available:
            selected.add(mapped)
        elif token in available:
            selected.add(token)

    if not selected:
        return sorted(available)[:60]

    return sorted(selected)[:64]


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
        "Using 'cap' as denominator correlates strongly (>0.70) with active OS portfolio alphas (e.g. P07K2WdL)."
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
    prior_experiments: list[CandidateExperiment] | list[Any] | None,
) -> str:
    """Format recent simulation results into concise, actionable feedback."""
    if not prior_experiments:
        return ""

    lines: list[str] = ["Prior Simulation Results & Metric Feedback:"]
    count = 0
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
            lines.append(f"- Alpha: '{expr}' | Status: FAILED | Reason: {reason}")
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
                if isinstance(c, dict) and c.get("result") == "FAIL" and c.get("name") is not None
            ]
            checks_str = (
                f" | Failed Checks: {', '.join(failed_checks)}"
                if failed_checks
                else ""
            )

            lines.append(
                f"- Alpha: '{expr}' | Sharpe: {sharpe:.2f} | "
                f"Turnover: {turnover:.2f} | Fitness: {fitness:.2f} | "
                f"Rejections: {reasons_str}{checks_str}"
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
                    f"  => Biểu thức '{expr}' đạt Sharpe={sharpe:.2f} nhưng bị vi phạm Turnover={turnover:.2f}. "
                    "Hãy áp dụng toán tử ts_decay_linear hoặc ts_mean để kéo Turnover xuống dưới 0.70 mà vẫn duy trì Sharpe > 1.25."
                )
            elif (
                "CONCENTRATED_WEIGHT" in reasons_combined
                or "SUB_UNIVERSE" in reasons_combined
                or "VARIANCE" in reasons_combined
            ):
                lines.append(
                    f"  => Biểu thức '{expr}' bị vi phạm CONCENTRATED_WEIGHT. "
                    "Hãy áp dụng toán tử group_rank hoặc group_neutralize (ví dụ: group_rank(expr, subindustry) hoặc group_neutralize(expr, subindustry)) để phân bổ lại trọng số."
                )
            elif sharpe < 1.25 or "LOW_SHARPE" in reasons_combined:
                lines.append(
                    f"  => Biểu thức '{expr}' có Sharpe={sharpe:.2f} < 1.25. "
                    "Hãy kết hợp tín hiệu ngắn hạn với tín hiệu trung hạn bằng cách cộng/nhân với ts_rank(close, 20) hoặc ts_zscore(returns, 10)."
                )
            elif fitness < 1.0:
                lines.append(
                    "  => Low Fitness despite good Sharpe: Signal is likely overcrowded. "
                    "Switch to FUNDAMENTALS (ebitda, roe, eps, fcf, debt/equity) or use volatility normalization."
                )
            else:
                lines.append("  => Positive Pattern: Keep this structural pattern.")
        elif reasons:
            reason = reasons[0]
            lines.append(f"- Alpha: '{expr}' | Status: FAILED | Reason: {reason}")
            lines.append("  => Lesson: Check syntax and valid field/operator usage.")
        else:
            lines.append(
                f"- Alpha: '{expr}' | Status: FAILED | "
                "Reason: Experiment unverified or failed static validation"
            )
            lines.append("  => Lesson: Check syntax and valid field/operator usage.")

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


class AlphaGenerator:
    """Ask the LLM for ideas, then make the local compiler the source of truth."""

    def __init__(
        self,
        *,
        client: OpenAICompatibleClient,
        catalog: BrainCatalog,
        prompt_version: str = "alpha-generation-v2",
        max_candidates: int = 8,
    ) -> None:
        self.client = client
        self.compiler = ExpressionCompiler(catalog)
        self.prompt_version = prompt_version
        self.max_candidates = max(1, min(max_candidates, 32))

    def generate(
        self,
        packet: ResearchPacket,
        *,
        prior_experiments: list[CandidateExperiment] | None = None,
        cartography: Any | None = None,
        known_correlations: list[dict[str, Any]] | list[Any] | Any | None = None,
        memory: Any | None = None,
        topic: str | None = None,
    ) -> GenerationResult:
        context = "\n".join(
            f"[{claim.claim_id}] {claim.text} (sources: {', '.join(claim.source_ids)})"
            for claim in packet.claims
        )
        prompt_fields = _select_prompt_fields(
            self.compiler.catalog, packet, topic=topic
        )
        feedback_section = _build_prior_feedback(prior_experiments)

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
            "Aim for high Sharpe (> 1.25), Fitness (> 1.0), "
            "and low Turnover (< 0.30-0.40).\n\n"
            "FASTEXPR Syntax Rules:\n"
            "- Always wrap outer expressions in dynamic decay smoothing: "
            "ts_decay_linear(expr, d) or ts_mean(expr, d) with dynamic decay windows "
            "d in {3, 5, 8, 10, 15, 20} matching signal horizon (fast reversal d=3-5 "
            "vs medium momentum d=8-10 vs slow trend d=15-20) "
            "to ensure turnover < 0.40.\n"
            "- Group operators take group argument: group_rank(expr, subindustry), "
            "group_neutralize(expr, subindustry).\n"
            "- Time-series operators take lookback window d in {3, 5, 8, 10, 15, 20} "
            "matching signal frequency.\n"
            "- Combine volume/volatility weighting (e.g. ts_rank(volume, 10), "
            "ts_std_dev(returns, 20), vwap) with group neutralization "
            "to improve Sharpe.\n"
            "- Never invent citations, credentials, or submit actions.\n\n"
            "CRITICAL RULES TO AVOID COMMON FAILURES:\n"
            "- DO NOT use close-open as the SOLE primary signal (overcrowded, "
            "always gets INFERIOR grade on WQ platform).\n"
            "- DO NOT nest rank() more than 2 times (deep rank stacking "
            "dilutes signal: Sharpe drops from 1.69 to 0.66).\n"
            "- DO NOT use expressions without ts_decay_linear/ts_mean wrapper "
            "(raw signals have turnover > 1.0).\n"
            "- DO NOT use event-type fields (previous_close_price, "
            "current_to_average_volume_ratio) inside ts_delay/subtract.\n"
            "- DO NOT use decay window d < 5 for non-reversal signals.\n\n"
            "MULTI-FACTOR BLENDING REQUIREMENT:\n"
            "Single-factor signals have low Sharpe (< 0.60). Each batch MUST generate expressions that BLEND at least "
            "1 Fundamental Ratio (sales/equity, cashflow_op/equity, ebitda/assets, operating_income/assets, liabilities/assets) "
            "with 1 Price/Volume or Intraday Signal (divide(subtract(open, close), add(subtract(high, low), 0.001)), divide(subtract(close, vwap), vwap), ts_delta(close, 5)).\n"
            "Canonical Multi-Factor Blending Template:\n"
            "group_neutralize(ts_decay_linear(add(group_rank(Fundamental_Ratio, subindustry), group_rank(Price_Volume_Signal, subindustry)), decay), subindustry)\n\n"
            "SIGNAL DIVERSITY REQUIREMENT:\n"
            "Each batch MUST include expressions using DIFFERENT primary data:\n"
            "  1. At least 1 expression using fundamental data "
            "(ebitda, roe, eps, pe, pb, debt/equity, fcf)\n"
            "  2. At least 1 expression using volatility normalization "
            "(divide by ts_std_dev(returns, N))\n"
            "  3. At least 1 expression using volume dynamics "
            "(ts_rank(volume, N), divide(volume, adv20))\n"
        )
        if correlation_section:
            system_prompt += f"\n\n{correlation_section}"

        user_prompt_parts = [
            f"Prompt version: {self.prompt_version}",
            f"Research hypothesis: {packet.hypothesis}",
            f"Allowed fields: {', '.join(prompt_fields)}",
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
            f"Produce a concise hypothesis and 1 to {self.max_candidates} "
            "distinct expressions. Select dynamic decay windows d in "
            "{3, 5, 8, 10, 15, 20} "
            "matching signal horizon (fast reversal d=3-5 vs medium momentum "
            "d=8-10 vs slow trend d=15-20) "
            "and incorporate volume/volatility weighting to ensure high "
            "Fitness (> 1.0) "
            "and low Turnover (< 0.30-0.40).\n\n"
            "PROVEN WINNING PATTERN (Fitness=1.01, Sharpe=1.53, Turnover=0.32):\n"
            "  ts_decay_linear(group_neutralize(divide(subtract(open,close),"
            "multiply(vwap,ts_std_dev(returns,20))),subindustry),10)\n"
            "KEY: volatility normalization + VWAP normalization + "
            "group neutralization + moderate decay(10)\n\n"
            "DIVERSE TEMPLATES (use as structural inspiration, not verbatim):\n"
            "1. Volatility-normalized reversal (BEST PATTERN):\n"
            "   ts_decay_linear(group_neutralize(divide(subtract(open,close),"
            "multiply(vwap,ts_std_dev(returns,20))),subindustry),10)\n"
            "2. Fundamental value (earnings quality):\n"
            "   ts_decay_linear(group_rank(divide(ebitda,assets),"
            "subindustry),20)\n"
            "3. Cash flow momentum:\n"
            "   ts_decay_linear(group_neutralize(divide(fcf,cap),"
            "subindustry),15)\n"
            "4. Multi-timeframe momentum with vol weighting:\n"
            "   ts_decay_linear(group_neutralize(divide(ts_delta(close,20),"
            "multiply(close,ts_std_dev(returns,20))),subindustry),10)\n"
            "5. Volume-price divergence:\n"
            "   ts_decay_linear(group_neutralize(divide(ts_rank(volume,20),"
            "ts_rank(returns,20)),subindustry),8)\n"
            "6. Low volatility factor:\n"
            "   ts_decay_linear(-group_rank(ts_std_dev(returns,60),"
            "subindustry),20)\n"
            "7. Earnings yield:\n"
            "   ts_decay_linear(group_rank(divide(ebit,cap),"
            "subindustry),15)\n"
            "8. Balance sheet strength:\n"
            "   ts_decay_linear(group_neutralize(divide(subtract(assets,"
            "liabilities),cap),subindustry),20)\n\n"
            "The expressions array must not be empty. Generate DIVERSE signals "
            "across different data categories."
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
            temperature=0.2,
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
            # Strong bonus for decay smoothing (critical for turnover)
            if "ts_decay_linear" in low or "ts_mean" in low:
                score += 15
            # Bonus for volatility normalization (proven Fitness booster)
            if "ts_std_dev" in low or "stddev" in low:
                score += 12
            # Bonus for vwap normalization
            if "vwap" in low:
                score += 8
            # Bonus for volume confirmation
            if "volume" in low or "ts_rank" in low or "adv20" in low:
                score += 5
            # Bonus for group neutralization
            if "group_neutralize" in low:
                score += 6
            elif "group_rank" in low:
                score += 3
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
            }
            if any(f in low for f in fundamental_fields):
                score += 10
            if "returns" in low:
                score += 2
            # Penalty for deep nesting (count nested rank calls)
            rank_count = low.count("rank(")
            if rank_count > 2:
                score -= 15 * (rank_count - 2)
            # Penalty for no decay smoothing
            if "ts_decay_linear" not in low and "ts_mean" not in low:
                score -= 20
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
        selected_exprs = sorted_valid_exprs[: self.max_candidates]

        for index, expression in enumerate(selected_exprs):
            candidate = self.compiler.compile(
                candidate_id=f"candidate-{packet.packet_id}-{index + 1}",
                expression=expression,
                lineage=[packet.packet_id, self.prompt_version],
            )
            seen.add(candidate.fingerprint)
            candidates.append(candidate)

        if not candidates:
            avail_fields = self.compiler.catalog.field_names
            raw_fallbacks = [
                # Category 1: PROVEN WINNER - Volatility-normalized reversal
                "ts_decay_linear(group_neutralize(divide(subtract(open,close),"
                "multiply(vwap,ts_std_dev(returns,20))),subindustry),10)",
                # Category 2: Fundamental - Earnings Yield
                "ts_decay_linear(group_rank(divide(ebit,cap),subindustry),15)",
                # Category 3: Fundamental - Balance Sheet Strength
                "ts_decay_linear(group_neutralize(divide(subtract(assets,"
                "liabilities),cap),subindustry),20)",
                # Category 4: Fundamental - Return on Equity
                "ts_decay_linear(group_rank(roe,subindustry),20)",
                # Category 5: Fundamental - Cash Flow
                "ts_decay_linear(group_neutralize(divide(free_cash_flow,cap),"
                "subindustry),15)",
                # Category 6: Volatility - Low Vol Factor
                "ts_decay_linear(multiply(group_rank(ts_std_dev(returns,60),subindustry),-1),20)",
                # Category 7: Volume-Price Divergence
                "ts_decay_linear(group_neutralize(divide(ts_rank(volume,20),"
                "ts_rank(returns,20)),subindustry),8)",
                # Category 8: Multi-timeframe Momentum with Vol Normalization
                "ts_decay_linear(group_neutralize(divide(ts_delta(close,20),"
                "multiply(close,ts_std_dev(returns,20))),subindustry),10)",
                # Category 9: Fundamental - Valuation (Price-to-Book)
                "ts_decay_linear(group_rank(divide(1,pb),subindustry),15)",
                # Category 10: Earnings Momentum
                "ts_decay_linear(group_rank(ts_delta(ebitda,60),subindustry),15)",
                # Category 11: Profitability Quality
                "ts_decay_linear(group_neutralize(divide(gross_profit,assets),"
                "subindustry),20)",
                # Category 12: Volume Dynamics
                "ts_decay_linear(group_rank(divide(volume,adv20),subindustry),5)",
                # Category 13: Liquidity-Adjusted Reversal
                "ts_decay_linear(multiply(group_rank(divide(subtract(close,vwap),"
                "vwap),subindustry),-1),5)",
                # Category 14: Debt Quality
                "ts_decay_linear(multiply(group_rank(divide(debt,ebitda),subindustry),-1),20)",
            ]
            fallbacks: list[str] = []
            for fb in raw_fallbacks:
                # Map field if necessary e.g. free_cash_flow -> fcf if free_cash_flow not in catalog
                fb_expr = fb
                if "free_cash_flow" in fb_expr and "free_cash_flow" not in avail_fields and "fcf" in avail_fields:
                    fb_expr = fb_expr.replace("free_cash_flow", "fcf")
                val = self.compiler.validate(fb_expr)
                if val.valid:
                    fallbacks.append(val.normalized_expression)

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
