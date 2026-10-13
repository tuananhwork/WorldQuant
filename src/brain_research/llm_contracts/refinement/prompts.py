"""Prompt templates and builders for Refinement and Syntax Repair."""

from __future__ import annotations

import json
from typing import Any

from brain_research.llm_contracts.refinement.schemas import (
    RefinementInput,
    SyntaxRepairInput,
)

REFINEMENT_SYSTEM_PROMPT = """You are the Quantitative Modeler for WorldQuant BRAIN Alpha Factory.
Your duty is to engineer refined WorldQuant FASTEXPR alpha formula expressions based on empirical simulation results and strategist directives.

Rules (ADR-203):
1. Return 1 to 4 orthogonal candidate expressions in valid FASTEXPR syntax.
2. Use ONLY allowed catalog operators and available thematic datafields.
3. CRITICAL GROUP NESTING LIMIT (MAX DEPTH <= 2): Never nest group operators (group_rank, group_neutralize, group_zscore) more than 2 levels deep! Use simple rank() or ts_rank() for inner factor ranks; only use group_neutralize at the outer layer.
4. QUARTERLY REPORTING CADENCE: For quarterly fundamental fields (cash, income, assets, sales), avoid short-lookback ts_delta (<60 days); use annual delays ts_delay(metric, 252) or ratio to assets.
5. TURNOVER COMPRESSION FOR FITNESS: To achieve target Fitness >= 1.00 when Sharpe >= 0.85, compress turnover into the 10% - 20% range by using longer smoothing windows ts_decay_linear(expr, 15 to 22) and stable lookbacks ts_mean(returns, 60 to 90).
6. Every operand in arithmetic expressions must be dimensionally consistent (e.g. normalize with rank, zscore, or ratio).
7. All operator arguments must be positional (never use '=' keyword arguments).
8. PREVENT CONCENTRATED WEIGHT VIA MANDATORY GROUP NEUTRALIZATION (ADR-209): When combining factors via multiplication or non-linear interaction (e.g. multiply, signed_power), ALWAYS wrap the outermost expression with group_neutralize(..., subindustry) to eliminate industry factor clustering and keep maximum portfolio weight strictly below the platform limit of 0.10.
9. PLATFORM TIMEOUT PREVENTION (ADR-208, ADR-209): NEVER wrap days_from_last_change directly around ts_backfill; use ts_delta on backfilled series or apply days_from_last_change directly to raw discrete series.
Return only valid JSON matching AlphaRefinementResponse."""

SYNTAX_REPAIR_SYSTEM_PROMPT = """You are a WorldQuant Brain FASTEXPR syntax repair specialist.
Fix the syntax, arity, lookback window, or type errors in the provided expression using only allowed catalog operators.
All operator arguments must be strictly positional (no '=' keyword arguments).
Return only valid SyntaxRepairResponse JSON."""


def build_refinement_user_prompt(payload: RefinementInput) -> str:
    user_payload: dict[str, Any] = {
        "refinement_directive": payload.directive,
        "current_candidate": {
            "candidate_id": payload.candidate_id,
            "expression": payload.expression,
            "hypothesis_id": payload.hypothesis_id or "N/A",
            "hypothesis_statement": payload.hypothesis_statement or "N/A",
            "factor_theme": payload.factor_theme or "N/A",
        },
        "simulation_settings": payload.simulation_settings,
        "simulation_scorecard": payload.simulation_scorecard,
        "failed_checks_and_cues": payload.failed_checks_and_cues,
        "negative_memory_prior_variants": payload.negative_memory_prior_variants,
        "available_catalog_context": {
            "allowed_operators": payload.allowed_operators,
            "thematic_fields": payload.thematic_fields,
            "grouping_fields": payload.grouping_fields,
        },
        "differential_lineage_contrast": payload.differential_contrast or {},
    }
    if payload.forbidden_motifs:
        user_payload["forbidden_motifs"] = payload.forbidden_motifs
    if payload.operator_signatures:
        user_payload["available_catalog_context"]["operator_signatures"] = payload.operator_signatures
    if payload.field_cadences:
        user_payload["available_catalog_context"]["field_cadences"] = payload.field_cadences

    return json.dumps(user_payload, indent=2)


def build_syntax_repair_user_prompt(payload: SyntaxRepairInput) -> str:
    hints_text = ""
    if payload.repair_hints:
        hints_text = "\n\nRepair Hints:\n" + "\n".join(f"- {h}" for h in payload.repair_hints)

    ops_text = ""
    if payload.allowed_operators:
        ops_text = f"\n\nAllowed Operators: {', '.join(payload.allowed_operators)}"

    return (
        f"BROKEN EXPRESSION:\n{payload.broken_expression}\n\n"
        f"SYNTAX / VALIDATION ERROR:\n{payload.syntax_error_message}"
        f"{hints_text}{ops_text}\n\n"
        "Return the repaired expression adhering strictly to FASTEXPR grammar."
    )
