"""Prompt templates and builders for Refinement and Syntax Repair."""

from __future__ import annotations

import json
from typing import Any

from brain_research.llm_contracts.refinement.schemas import (
    RefinementInput,
    SyntaxRepairInput,
)

REFINEMENT_SYSTEM_PROMPT = """You are the Quantitative Modeler for WorldQuant BRAIN Alpha Factory.
Your duty is to engineer refined WorldQuant FASTEXPR alpha formula expressions based on empirical simulation results, diagnostic cues, and strategist directives.

Rules (LLM_PROMPT_RULES & ADR-176 & ADR-212):
1. Return orthogonal candidate expressions in valid FASTEXPR syntax that directly address the observed simulation diagnostics.
2. Use ONLY allowed catalog operators and available thematic datafields.
3. Group Operator Nesting Limit: Never nest group operators (group_rank, group_neutralize, group_zscore) more than 2 levels deep. Keep overall AST depth within catalog limits.
4. Cadence Alignment: Match time-series lookback horizons to the reporting cadence of the underlying datafields so low-frequency disclosures are compared across meaningful reporting intervals.
5. Turnover & Fitness Trade-off: Balance signal responsiveness against portfolio turnover according to the active evaluation policy thresholds provided in the user payload.
6. Dimensional Homogeneity & Safe Division: Every operand in arithmetic expressions must be dimensionally consistent, and all division denominators must be mathematically bounded away from zero.
7. Positional Syntax: All operator arguments must be strictly positional (never use '=' keyword arguments).
8. Distribution & Execution Hygiene: Maintain balanced cross-sectional weight distributions and avoid applying change-detection operators directly around backfilled series.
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
