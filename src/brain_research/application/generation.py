"""Structured hypothesis and expression generation behind typed boundaries."""

from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timezone

from pydantic import Field

from brain_research.application.llm import OpenAICompatibleClient
from brain_research.domain.alpha import BrainCatalog, ExpressionCompiler
from brain_research.domain.models import (
    AlphaCandidate,
    CandidateExperiment,
    ResearchPacket,
    StrictModel,
)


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
    "free_cash_flow",
    "interest_expense",
    "inventory",
    # Other
    "dividend",
    "split",
    "market",
)


def _select_prompt_fields(catalog: BrainCatalog, packet: ResearchPacket) -> list[str]:
    """Select a focused subset of catalog fields to minimize prompt tokens."""
    available = set(catalog.field_names)
    selected: set[str] = set()

    for field in CORE_PROMPT_FIELDS:
        if field in available:
            selected.add(field)

    claims_text = " ".join(c.text for c in packet.claims)
    pats_text = " ".join(packet.formula_patterns)
    packet_text = f"{packet.hypothesis} {pats_text} {claims_text}"
    tokens = re.findall(r"[A-Za-z_][A-Za-z0-9_]*", packet_text)
    for token in tokens:
        if token.lower() in available:
            selected.add(token.lower())
        elif token in available:
            selected.add(token)

    if not selected:
        return sorted(catalog.field_names)[:60]

    return sorted(selected)[:64]


def _build_prior_feedback(
    prior_experiments: list[CandidateExperiment] | None,
) -> str:
    """Format recent simulation results and metrics into actionable prompt feedback."""
    if not prior_experiments:
        return ""

    lines: list[str] = ["Prior Simulation Results & Metric Feedback:"]
    count = 0
    for exp in reversed(prior_experiments):
        if count >= 4:
            break
        expr = exp.candidate.expression
        sim = exp.simulation
        eval_dec = exp.evaluation

        if sim is None:
            continue

        count += 1
        if sim.status.value == "FAILED":
            reason = sim.error_code or "Simulation error on backend"
            lines.append(f"- Alpha: '{expr}' | Status: FAILED | Reason: {reason}")
            lines.append(
                "  => Lesson: Avoid invalid operator usage or event-type arguments."
            )
        elif sim.status.value == "SUCCEEDED":
            metrics = sim.metrics
            sharpe = metrics.get("sharpe", 0.0)
            turnover = metrics.get("turnover", 0.0)
            fitness = metrics.get("fitness", 0.0)
            reasons = eval_dec.rejection_reasons if eval_dec else []
            reasons_str = ", ".join(reasons) or "None"

            lines.append(
                f"- Alpha: '{expr}' | Sharpe: {sharpe:.2f} | "
                f"Turnover: {turnover:.2f} | Fitness: {fitness:.2f} | "
                f"Rejections: {reasons_str}"
            )

            if turnover > 0.70:
                lines.append(
                    "  => CRITICAL: High Turnover (> 0.70). MUST apply "
                    "ts_decay_linear(expr, d) with d >= 10 to reduce turnover "
                    "below 0.40. DO NOT use raw signals without decay wrapper. "
                    "Consider d=15 or d=20 for fundamental signals."
                )
            elif fitness < 1.0 and sharpe >= 1.25:
                lines.append(
                    "  => Low Fitness despite good Sharpe: Signal is likely "
                    "overcrowded (close-open pattern). Switch to FUNDAMENTALS "
                    "(ebitda, roe, eps, free_cash_flow, debt/equity) or "
                    "use volatility normalization: "
                    "divide(signal, ts_std_dev(returns, 20)). "
                    "Also try group_neutralize instead of group_rank."
                )
            elif sharpe < 1.25:
                lines.append(
                    "  => Low Sharpe: Avoid deep rank() nesting. Use simpler "
                    "expressions with 3-5 operators max. Combine price signals "
                    "with volume confirmation: ts_rank(volume, 10). "
                    "Consider fundamental ratios (pe, pb, roe) for uncorrelated "
                    "alpha sources."
                )
            else:
                lines.append("  => Positive Pattern: Keep this structural pattern.")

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
    ) -> GenerationResult:
        context = "\n".join(
            f"[{claim.claim_id}] {claim.text} (sources: {', '.join(claim.source_ids)})"
            for claim in packet.claims
        )
        prompt_fields = _select_prompt_fields(self.compiler.catalog, packet)
        feedback_section = _build_prior_feedback(prior_experiments)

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
            "SIGNAL DIVERSITY REQUIREMENT:\n"
            "Each batch MUST include expressions using DIFFERENT primary data:\n"
            "  1. At least 1 expression using fundamental data "
            "(ebitda, roe, eps, pe, pb, debt/equity, free_cash_flow)\n"
            "  2. At least 1 expression using volatility normalization "
            "(divide by ts_std_dev(returns, N))\n"
            "  3. At least 1 expression using volume dynamics "
            "(ts_rank(volume, N), divide(volume, adv20))\n"
        )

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
            "   ts_decay_linear(group_neutralize(divide(free_cash_flow,cap),"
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
                "ebitda", "roe", "roa", "roic", "eps", "pe", "pb", "ps",
                "debt", "equity", "assets", "liabilities", "free_cash_flow",
                "gross_profit", "net_income", "ebit", "sales", "bookvalue",
                "cap", "operating_income", "gross_margin",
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

        expressions = sorted(raw_expressions, key=_expression_priority)[
            : self.max_candidates
        ]

        for index, expression in enumerate(expressions):
            validation = self.compiler.validate(expression)
            if not validation.valid:
                rejected.append(expression)
                continue
            candidate = self.compiler.compile(
                candidate_id=f"candidate-{packet.packet_id}-{index + 1}",
                expression=validation.normalized_expression,
                lineage=[packet.packet_id, self.prompt_version],
            )
            if candidate.fingerprint in seen:
                rejected.append(expression)
                continue
            seen.add(candidate.fingerprint)
            candidates.append(candidate)

        if not candidates:
            fallbacks = [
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
                "ts_decay_linear(-group_rank(ts_std_dev(returns,60),"
                "subindustry),20)",
                # Category 7: Volume-Price Divergence
                "ts_decay_linear(group_neutralize(divide(ts_rank(volume,20),"
                "ts_rank(returns,20)),subindustry),8)",
                # Category 8: Multi-timeframe Momentum with Vol Normalization
                "ts_decay_linear(group_neutralize(divide(ts_delta(close,20),"
                "multiply(close,ts_std_dev(returns,20))),subindustry),10)",
                # Category 9: Fundamental - Valuation (Price-to-Book)
                "ts_decay_linear(group_rank(divide(1,pb),subindustry),15)",
                # Category 10: Earnings Momentum
                "ts_decay_linear(group_rank(ts_delta(ebitda,60),"
                "subindustry),15)",
                # Category 11: Profitability Quality
                "ts_decay_linear(group_neutralize(divide(gross_profit,assets),"
                "subindustry),20)",
                # Category 12: Volume Dynamics
                "ts_decay_linear(group_rank(divide(volume,adv20),"
                "subindustry),5)",
                # Category 13: Liquidity-Adjusted Reversal
                "ts_decay_linear(-group_rank(divide(subtract(close,vwap),"
                "vwap),subindustry),5)",
                # Category 14: Debt Quality
                "ts_decay_linear(-group_rank(divide(debt,ebitda),"
                "subindustry),20)",
            ]
            for fb_idx, expression in enumerate(fallbacks):
                if len(candidates) >= self.max_candidates:
                    break
                validation = self.compiler.validate(expression)
                if validation.valid:
                    candidate = self.compiler.compile(
                        candidate_id=f"candidate-{packet.packet_id}-fb-{fb_idx + 1}",
                        expression=validation.normalized_expression,
                        lineage=[packet.packet_id, self.prompt_version],
                    )
                    if candidate.fingerprint not in seen:
                        seen.add(candidate.fingerprint)
                        candidates.append(candidate)

        return GenerationResult(
            prompt_version=self.prompt_version,
            prompt_hash=prompt_hash,
            model_name=self.client.current_model_name,
            generated_at=datetime.now(timezone.utc),
            candidates=candidates,
            rejected_expressions=rejected,
            usage=self.client.last_usage,
        )
