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

CORE_PROMPT_FIELDS: tuple[str, ...] = (
    "close",
    "open",
    "high",
    "low",
    "volume",
    "vwap",
    "returns",
    "cap",
    "sharesout",
    "subindustry",
    "sector",
    "industry",
    "market",
    "dividend",
    "split",
    "cash",
    "debt",
    "equity",
    "assets",
    "sales",
    "ebit",
    "ebitda",
    "net_income",
    "operating_income",
    "roe",
    "roa",
    "eps",
    "bookvalue",
    "free_cash_flow",
    "gross_profit",
    "interest_expense",
    "inventory",
    "liabilities",
    "pe",
    "pb",
    "ps",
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
                    "  => High Turnover Lesson: Signal has high turnover (> 0.70). "
                    "Apply dynamic time-series smoothing ts_decay_linear(expr, d) "
                    "or ts_mean(expr, d) with dynamic decay windows d in "
                    "{3, 5, 8, 10, 15, 20} "
                    "matched to signal horizon (fast reversal d=3-5 vs slow trend "
                    "d=15-20) "
                    "to reduce turnover below 0.30-0.40."
                )
            elif sharpe < 1.0 or fitness < 1.0:
                lines.append(
                    "  => Low Fitness/Sharpe Lesson: Incorporate volume weighting "
                    "(multiply(rank(expr), ts_rank(volume, 10))), volatility weighting "
                    "(divide(expr, ts_std_dev(returns, 20))), or vwap normalization "
                    "(divide(expr, vwap)) combined with group_rank(..., subindustry) "
                    "and dynamic decay smoothing ts_decay_linear(..., d) with "
                    "d in {3, 5, 8, 10, 15, 20}."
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
            "and low Turnover (< 0.30-0.40).\n"
            "FASTEXPR Syntax Rules:\n"
            "- Always wrap outer expressions in dynamic decay smoothing: "
            "ts_decay_linear(expr, d) or ts_mean(expr, d) with dynamic decay windows "
            "d in {3, 5, 8, 10, 15, 20} matching signal horizon (fast reversal d=3-5 "
            "vs medium momentum d=8-10 vs slow trend d=15-20) "
            "to ensure turnover < 0.40.\n"
            "- Group operators take group argument: group_rank(expr, subindustry), "
            "group_neutralize(expr, subindustry), group_zscore(expr, subindustry).\n"
            "- Time-series operators take lookback window d in {3, 5, 8, 10, 15, 20} "
            "matching signal frequency.\n"
            "- Combine volume/volatility weighting (e.g. ts_rank(volume, 10), "
            "ts_std_dev(returns, 20), vwap)\n  with group neutralization "
            "to improve Sharpe.\n"
            "- Never invent citations, credentials, or submit actions."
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
            "and low Turnover (< 0.30-0.40).\n"
            "Proven structural templates:\n"
            "1. Fast reversal (d=3, 5):\n"
            "   ts_decay_linear(-group_rank(divide(subtract(close, open), vwap), "
            "subindustry), 3)\n"
            "2. Volume-weighted medium momentum (d=8, 10):\n"
            "   ts_decay_linear(multiply(group_rank(returns, subindustry), "
            "ts_rank(volume, 8)), 8)\n"
            "3. Volatility-weighted slow trend (d=15, 20):\n"
            "   ts_decay_linear(group_neutralize(divide(subtract(close, open), "
            "ts_std_dev(returns, 20)), subindustry), 15)\n"
            "4. Volume-scaled mean reversion (d=10, 20):\n"
            "   ts_mean(multiply(rank(ts_delta(close, 5)), ts_rank(volume, 20)), 20)\n"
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
            if "ts_decay_linear" in low or "ts_mean" in low:
                score += 10
            if "volume" in low or "ts_rank" in low:
                score += 5
            if "ts_std_dev" in low or "stddev" in low or "vwap" in low:
                score += 5
            if "group_neutralize" in low or "group_rank" in low:
                score += 3
            if "returns" in low:
                score += 2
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
                # Category 1: Fundamental Data & Financial Ratios
                "ts_decay_linear(group_rank(divide(1, pb), subindustry), 3)",
                "ts_decay_linear(group_neutralize(roic, subindustry), 12)",
                "ts_decay_linear(-group_rank(pe, subindustry), 15)",
                # Category 2: Analyst Estimates & Earnings Momentum
                "ts_decay_linear(group_rank(roe, subindustry), 20)",
                "ts_decay_linear(group_rank(ts_delta(ebitda, 60), subindustry), 15)",
                # Category 3: Volume & Volatility Dynamics
                "ts_decay_linear(group_rank(divide(volume, adv20), subindustry), 5)",
                "ts_decay_linear("
                "-group_rank(ts_std_dev(returns, 20), subindustry), 8)",
                "ts_decay_linear("
                "multiply(group_rank(returns, subindustry), ts_rank(volume, 20)), 12)",
                # Category 4: Multi-Timeframe Trend & Momentum
                "ts_decay_linear(group_rank(ts_delta(close, 5), subindustry), 3)",
                "ts_decay_linear(group_rank(ts_delta(close, 20), subindustry), 8)",
                "ts_decay_linear(group_rank(ts_delta(close, 60), subindustry), 15)",
                # Category 5: Liquidity Imbalance & Microstructure Reversal
                "ts_decay_linear("
                "-group_rank(divide(subtract(close, open), vwap), subindustry), 3)",
                "ts_decay_linear("
                "-group_rank(divide(subtract(close, vwap), vwap), subindustry), 5)",
                "ts_decay_linear("
                "group_neutralize(divide(turnover, adv20), subindustry), 20)",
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
