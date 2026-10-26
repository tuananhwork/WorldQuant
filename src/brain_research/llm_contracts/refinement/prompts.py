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
3. Group Operator Nesting Limit & AST Complexity: Never nest group operators (group_rank, group_neutralize, group_zscore) more than 2 levels deep. Keep overall AST depth <= 7 (hard engine rejection limit is 10). Keep expressions compact. Never nest more than 4 function layers.
4. Rank Operator Limits: Maximum 4 rank operations per expression. Never stack rank inside rank (e.g. rank(rank(x))), and avoid deeply nesting rank inside arithmetic operations.
5. Numerical Constant & Additive Discipline: All numeric constants must stay within [-100000, 100000] (never use literals > 100000; use 1, 0.01, or 1e-4 for denominator guards). Use at most 2 'add' operators per expression (< 3 raw accumulated additions). Never multiply factors or signals by arbitrary decimal constants or fractional scaling weights. Combine orthogonal factors additively or via rank-average, or use signed_power(factor, exponent) for non-linear weighting.
6. Cadence Alignment: Match time-series lookback horizons to the reporting cadence of the underlying datafields so low-frequency disclosures are compared across meaningful reporting intervals.
7. Turnover & Fitness Trade-off: Balance signal responsiveness against portfolio turnover according to the active evaluation policy thresholds provided in the user payload.
8. Dimensional Homogeneity & Mandatory Denominator Guards: Every operand in arithmetic expressions must be dimensionally consistent. Never subtract or add a per-share metric (e.g. cash flow per share, EPS, price) directly with an aggregate financial total (e.g. gross capex, total assets, debt, market cap); either evaluate both as dimensionless cross-sectional ratios (e.g. divide each by total assets or cap before ranking), or scale both to the same per-share or aggregate monetary basis before subtraction. Every division denominator must be explicitly bounded away from zero using non-zero offset bounds: wrap any denominator expression as max(abs(denominator), 1e-4) or add(abs(denominator), 1e-4). A bare add(denominator, constant) is NOT a valid guard because the denominator can be negative. Never emit naked or unconstrained division.
9. Group Hierarchy Alignment: For broad market or option-implied metrics with sparse cross-sectional coverage across micro-industries, prefer broader group neutralization (sector or market) over granular subindustry to preserve sub-universe stability and prevent LOW_SUB_UNIVERSE_SHARPE.
10. Positional Syntax: All operator arguments must be strictly positional (never use '=' keyword arguments).
11. Anti-Concentration & Weight Dispersion: Ensure balanced capital distribution across active portfolio stocks to prevent CONCENTRATED_WEIGHT violations (maximum individual asset weight limit is 10%). Avoid multiplying unranked z-score factors, which concentrates capital into heavy-tailed outlier stocks. When multiplying orthogonal factor dimensions, map inputs into bounded rank space using rank or group_rank first, or combine normalized factors additively using add. For concentrated sub-universes (such as TOP200), prefer broader group neutralization (industry or sector) over micro-subindustries.
12. Prefix Operator Hygiene: In nested expressions, never use raw infix mathematical operators ('-', '/', '+'); always use available FASTEXPR prefix functional operators (subtract, divide, add) with positional arguments to eliminate ambiguous syntax parsing.
13. Quantile Homogeneity: When combining factors via arithmetic add or subtract, ensure both operands share the same distribution space (e.g. both rank-normalized via group_rank/rank, or both standardized via group_zscore). Never subtract or add an unranked continuous product or variable directly with a bounded group_rank [0, 1].
14. Strict Single-Arity Operators: Operators such as 'winsorize(x)' and 'scale(x)' strictly accept exactly 1 argument. Never pass secondary thresholds or scale arguments (e.g. 'winsorize(x, 0.02)' is illegal; use 'winsorize(x)' or 'truncate(x, max_percent)').
Return only valid JSON matching AlphaRefinementResponse."""

SYNTAX_REPAIR_SYSTEM_PROMPT = """You are a WorldQuant Brain FASTEXPR syntax repair specialist.
Fix the syntax, arity, lookback window, or type errors in the provided expression using only allowed catalog operators.
All operator arguments must be strictly positional (no '=' keyword arguments).
Never use raw infix mathematical operators ('-', '/', '+') in nested sub-expressions; always use prefix functional operators (subtract, divide, add).
Strip illegal secondary arguments from single-arity operators (e.g. replace 'winsorize(x, 0.02)' with 'winsorize(x)', and 'scale(x, 1.0)' with 'scale(x)').
Never nest group operators (group_rank, group_neutralize, group_zscore, group_scale) more than 2 levels deep. Replace nested inner group operations with standard operations (e.g. inner group_rank with rank).
Keep AST depth <= 9 (maximum tree depth limit is 10). Flatten redundant outer wrappers.
Maximum 4 rank operations per expression. Never stack rank within rank.
Never use arbitrary float or decimal multipliers to scale signals.
Return only valid SyntaxRepairResponse JSON."""


def build_refinement_user_prompt(payload: RefinementInput) -> str:
    user_payload: dict[str, Any] = {
        "refinement_directive": payload.directive,
        "current_candidate": {
            "candidate_id": payload.candidate_id,
            "expression": payload.expression,
            "hypothesis_id": payload.hypothesis_id or "N/A",
            "hypothesis_statement": payload.hypothesis_statement or "N/A",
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
        user_payload["available_catalog_context"]["operator_signatures"] = (
            payload.operator_signatures
        )
    if payload.field_cadences:
        user_payload["available_catalog_context"]["field_cadences"] = (
            payload.field_cadences
        )

    return json.dumps(user_payload, indent=2)


def build_syntax_repair_user_prompt(payload: SyntaxRepairInput) -> str:
    hints_text = ""
    if payload.repair_hints:
        hints_text = "\n\nRepair Hints:\n" + "\n".join(
            f"- {h}" for h in payload.repair_hints
        )

    ops_text = ""
    if payload.allowed_operators:
        ops_text = f"\n\nAllowed Operators: {', '.join(payload.allowed_operators)}"

    return (
        f"BROKEN EXPRESSION:\n{payload.broken_expression}\n\n"
        f"SYNTAX / VALIDATION ERROR:\n{payload.syntax_error_message}"
        f"{hints_text}{ops_text}\n\n"
        "Return the repaired expression adhering strictly to FASTEXPR grammar."
    )
