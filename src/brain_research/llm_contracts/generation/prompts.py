"""Prompt templates and builders for Alpha Formula Generation (ADR-205).

Adheres strictly to LLM_PROMPT_RULES.md:
- 100% Pure Standard English
- Zero hardcoded sample alphas or prompt priming
- Dynamic catalog operators, datafields, and policy thresholds
"""

from __future__ import annotations

import json
from typing import Any

from brain_research.llm_contracts.generation.schemas import AlphaGenerationInput

GENERATION_SYSTEM_PROMPT = """You are a WorldQuant BRAIN quantitative alpha researcher generating FASTEXPR expressions.
Your mission is to translate economic hypotheses into mathematically elegant, high-conviction FASTEXPR alpha formulas.

CORE RULES (LLM_PROMPT_RULES & ADR-205 & ADR-206):
1. Syntax & Grammar: Formulate valid FASTEXPR expressions using only available catalog operators and datafields. All operator arguments must be strictly positional (never use '=' keyword arguments).
2. Operator Bounds & Nesting Hygiene: Avoid redundant defensive nesting of group operators. Never nest group_rank, group_neutralize, or group_zscore more than 2 levels deep. Use simple rank() or ts_rank() for inner factor cross-sections; apply group_neutralize only at the outer layer.
3. Cadence & Lookback Dynamics: For quarterly accounting fundamental fields, avoid ultra-short lookbacks (<60 days); use annual lookbacks ts_delay(field, 252) or scale by assets. For high-frequency price/volume metrics, use 5-20 day smoothing.
4. Scale Normalization: Ensure all operands in additions or subtractions are dimensionally consistent (e.g. normalize via rank, zscore, or ratio).
5. Cross-Sectional Orthogonality: Ensure intra-batch candidate diversity. Each candidate in the batch should explore distinct mathematical transformations of the hypothesis.
6. Factor Interaction & Scale Hygiene (ADR-206):
   - Scale & Horizon Alignment: Never subtract a quarterly metric directly from an annual consensus estimate. Normalize surprises by price (divide(actual_eps - consensus, close)) or forecast dispersion (eps_std).
   - Anti-Multiplication Trap: Do NOT multiply continuous group ranks together (multiply(group_rank, group_rank)), as this skews distributions toward zero and triggers CONCENTRATED_WEIGHT check failures. Combine orthogonal signals additively via weighted sums (add(rank_A, rank_B)) or use regime switches (trade_when).
   - Sub-Universe Sparsity Safeguard: Options implied volatility metrics are sparse in small caps outside TOP1000. When using options IV on TOP3000, apply multi-day decay (ts_decay_linear(10 to 20)) or condition exposure with liquidity filters (adv20) to safeguard Sub-Universe Sharpe.
7. Weight Concentration & Platform Execution Safety (ADR-209):
   - Mandatory Outer Neutralization: If you formulate an interactive product (multiply), ALWAYS wrap the outermost expression with group_neutralize(..., subindustry) to preserve uniform cross-sectional portfolio diversification below 0.10 max weight.
   - Platform Timeout Prevention: NEVER wrap days_from_last_change directly around ts_backfill; use ts_delta on backfilled series or apply days_from_last_change directly to raw discrete series.
Return only valid JSON matching GeneratedAlphaBatch."""


def build_generation_user_prompt(payload: AlphaGenerationInput) -> str:
    """Build technical English user prompt from structured AlphaGenerationInput."""
    if payload.user_prompt:
        return payload.user_prompt

    user_payload: dict[str, Any] = {
        "hypothesis": {
            "statement": payload.hypothesis_statement,
            "hypothesis_id": payload.hypothesis_id,
        },
        "simulation_environment": {
            "universe": payload.target_universe,
            "region": payload.target_region,
            "delay": payload.market_delay,
        },
        "available_catalog_context": {
            "candidate_fields": payload.candidate_fields,
            "allowed_operators": payload.allowed_operators,
            "grouping_fields": payload.grouping_fields,
        },
    }
    if payload.field_specifications:
        user_payload["available_catalog_context"]["field_specifications"] = payload.field_specifications
    if payload.reflection_directives:
        user_payload["strategic_reflection_directives"] = payload.reflection_directives
    if payload.prior_experiments:
        user_payload["prior_experiments_summary"] = payload.prior_experiments[:3]

    return (
        f"Generate 2 to 4 orthogonal FASTEXPR expressions for the following hypothesis context:\n"
        f"{json.dumps(user_payload, indent=2)}\n\n"
        "Return valid JSON matching GeneratedAlphaBatch with expressions strictly adhering to FASTEXPR grammar."
    )
