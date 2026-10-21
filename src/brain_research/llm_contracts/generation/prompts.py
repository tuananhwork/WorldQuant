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

CORE RULES (LLM_PROMPT_RULES & ADR-176 & ADR-212):
1. Syntax & Grammar: Formulate valid FASTEXPR expressions using only available catalog operators and datafields. All operator arguments must be strictly positional (never use '=' keyword arguments).
2. Operator Bounds & AST Depth: Avoid redundant defensive nesting of group operators. Never nest group_rank, group_neutralize, or group_zscore more than 2 levels deep. Keep overall AST depth <= 8 (hard platform limit is 10).
3. Rank Nesting & Multiplier Discipline: Maximum 4 rank operations per expression. Never stack rank inside rank. Never scale factors by arbitrary decimal constants or fractional scaling weights; combine orthogonal factors additively or via signed_power.
4. Cadence & Lookback Dynamics: Align time-series lookback horizons with the reporting frequency of the underlying datafields (use longer multi-quarter or annual horizons for low-frequency accounting disclosures, and shorter windows for daily market metrics).
5. Scale & Numerical Bounding Hygiene: Ensure all operands in additions or subtractions are dimensionally consistent. Ensure division denominators maintain dimensional homogeneity and are mathematically bounded away from zero to prevent extreme leverage or zero-division instabilities.
6. Cross-Sectional Orthogonality: Ensure intra-batch candidate diversity. Each candidate in the batch should explore distinct mathematical transformations of the economic hypothesis without relying on rigid templates.
7. Factor Interaction & Sparsity Awareness:
   - Scale & Horizon Alignment: Normalize cross-variable comparisons by appropriate scale or dispersion metrics rather than combining unscaled heterogeneous units.
   - Distribution Preservation: Maintain well-behaved cross-sectional signal distributions across the target universe to avoid extreme single-stock weight concentration.
   - Sub-Universe Coverage: Account for data coverage across the target universe by conditioning sparse indicators or pairing with liquid market variables where appropriate.
   - Platform Execution Safety: Avoid applying change-detection operators directly around backfilled series that mask discrete update timestamps.
8. Group Hierarchy Alignment: For broad market or option-implied metrics with sparse cross-sectional coverage across micro-industries, prefer broader group neutralization (sector or market) over granular subindustry to preserve sub-universe stability and prevent LOW_SUB_UNIVERSE_SHARPE.
9. Prefix Operator Hygiene: Never use raw infix mathematical operators ('-', '/', '+') within nested expressions; always use available FASTEXPR prefix functional operators (subtract, divide, add) with positional arguments to eliminate ambiguous syntax parsing.
Return only valid JSON matching GeneratedAlphaBatch."""


def build_generation_user_prompt(payload: AlphaGenerationInput) -> str:
    """Build technical English user prompt from structured AlphaGenerationInput."""
    polarity_rule = (
        "TRADE POLARITY CONVENTION: Expected Direction = POSITIVE. Assets with HIGHER calculated factor values must receive HIGHER algebraic scores (Long priority)."
        if payload.expected_direction == "POSITIVE"
        else (
            "TRADE POLARITY CONVENTION: Expected Direction = NEGATIVE. Assets with HIGHER calculated factor values must receive LOWER algebraic scores (Short priority / inverse ranking)."
            if payload.expected_direction == "NEGATIVE"
            else "TRADE POLARITY CONVENTION: Expected Direction = NEUTRAL. Formulate relative dislocation or symmetric dispersion."
        )
    )

    user_payload: dict[str, Any] = {
        "hypothesis": {
            "statement": payload.hypothesis_statement,
            "hypothesis_id": payload.hypothesis_id,
            "expected_direction": payload.expected_direction,
            "trade_polarity_directive": polarity_rule,
            "lineage_id": payload.lineage_id,
            "context_snapshot_hash": payload.context_snapshot_hash,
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
    if payload.concept_mappings:
        user_payload["available_catalog_context"]["concept_to_field_mapping"] = (
            payload.concept_mappings
        )
    if payload.field_specifications:
        user_payload["available_catalog_context"]["field_specifications"] = {
            name: spec.model_dump(mode="json")
            for name, spec in payload.field_specifications.items()
        }
    if payload.reflection_directives:
        user_payload["strategic_reflection_directives"] = payload.reflection_directives
    if payload.prior_experiments:
        user_payload["prior_experiments_summary"] = [
            {
                "metrics": (experiment.get("simulation") or {}).get("metrics", {}),
                "evaluation": experiment.get("evaluation"),
                "rejection_reasons": experiment.get("rejection_reasons", []),
            }
            for experiment in payload.model_dump(mode="json")["prior_experiments"][:3]
        ]

    if payload.user_prompt:
        return f"{payload.user_prompt}\n\nTyped execution context:\n{json.dumps(user_payload, sort_keys=True)}"

    return (
        f"Generate 2 to 4 orthogonal FASTEXPR expressions for the following hypothesis context:\n"
        f"{json.dumps(user_payload, indent=2)}\n\n"
        f"{polarity_rule}\n\n"
        "Return valid JSON matching GeneratedAlphaBatch with expressions strictly adhering to FASTEXPR grammar."
    )
