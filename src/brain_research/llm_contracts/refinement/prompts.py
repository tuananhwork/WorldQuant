"""Prompt templates and builders for Refinement and Syntax Repair."""

from __future__ import annotations

import json
from typing import Any

from brain_research.llm_contracts.constraints import (
    POLARITY_CONVENTION,
    SEMANTIC_PRINCIPLES,
    ExpressionConstraints,
    PolicyRequirements,
    render_expression_constraints,
    render_output_contract,
    render_platform_checks,
    render_policy_requirements,
)
from brain_research.llm_contracts.refinement.schemas import (
    RefinementInput,
    SyntaxRepairInput,
)

REFINEMENT_ROLE = """You are the Quantitative Modeler for WorldQuant BRAIN Alpha Factory.
Engineer refined FASTEXPR alpha expressions from empirical simulation results, diagnostic cues and the Strategist directives. Preserve the economic mechanism of the hypothesis and address the observed failures."""

REFINEMENT_PRINCIPLES = """MODELING PRINCIPLES:
1. Execute the Strategist diagnosis and directives; honor every forbidden motif.
2. Use only the allowed catalog operators, thematic datafields and grouping fields from the user message; follow the operator signatures it lists.
3. Read the diagnostics as measurements against the policy thresholds and decide the formulation yourself; trade responsiveness against turnover, and breadth against concentration, according to the policy.
4. Align lookback horizons with the reporting cadence of each datafield and the hypothesis holding horizon.
5. Combine terms only in a common distribution space and a common dimension; avoid arbitrary scaling constants.
6. Candidates in one response must differ in mathematical structure, not only in lookback values."""


def build_refinement_system_prompt(
    policy: PolicyRequirements | None = None,
    constraints: ExpressionConstraints | None = None,
    delay: int | None = None,
) -> str:
    """Compose the refinement system prompt from shared, validator-aligned blocks."""
    return "\n\n".join(
        [
            REFINEMENT_ROLE,
            render_policy_requirements(policy),
            render_platform_checks(policy, delay),
            render_expression_constraints(constraints),
            SEMANTIC_PRINCIPLES,
            POLARITY_CONVENTION,
            REFINEMENT_PRINCIPLES,
            render_output_contract(
                "Key 'refined_candidates': array of objects with 'expression', 'rationale' and "
                "'intended_improvements'."
            ),
        ]
    )


def build_syntax_repair_system_prompt(
    constraints: ExpressionConstraints | None = None,
) -> str:
    """Compose the syntax repair system prompt; repairs must stay minimal."""
    return "\n\n".join(
        [
            "You are a WorldQuant BRAIN FASTEXPR syntax repair specialist. Fix only the reported "
            "syntax, arity, lookback or type error using the allowed catalog operators. Keep the "
            "datafields and the economic structure of the expression unchanged; do not redesign "
            "the formula or retune parameters.",
            render_expression_constraints(constraints),
            "Operator arities and argument types are those of the operator catalog; remove or add "
            "arguments only to match the catalog signature.",
            render_output_contract("Key 'expression': the repaired expression string."),
        ]
    )


def build_refinement_user_prompt(payload: RefinementInput) -> str:
    user_payload: dict[str, Any] = {
        "refinement_directive": payload.directive,
        "current_candidate": {
            "candidate_id": payload.candidate_id,
            "expression": payload.expression,
            "hypothesis_id": payload.hypothesis_id or "N/A",
            "hypothesis_statement": payload.hypothesis_statement or "N/A",
            "factor_category": payload.factor_category or "N/A",
        },
        "simulation_settings": payload.simulation_settings,
        "simulation_scorecard": payload.simulation_scorecard,
        "failed_checks_and_cues": payload.failed_checks_and_cues,
        "negative_memory_prior_variants": payload.negative_memory_prior_variants,
        "available_catalog_context": {
            "allowed_operators": payload.allowed_operators,
            "curated_fields": payload.curated_fields,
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
    if payload.operator_signatures:
        ops_text += (
            "\n\nSignatures of the operators used (optional arguments in brackets are "
            "passed positionally, in order):\n"
            + "\n".join(f"- {line}" for line in payload.operator_signatures.values())
        )

    return (
        f"BROKEN EXPRESSION:\n{payload.broken_expression}\n\n"
        f"SYNTAX / VALIDATION ERROR:\n{payload.syntax_error_message}"
        f"{hints_text}{ops_text}\n\n"
        "Return the repaired expression."
    )


# Default prompts (no policy supplied) for linting and documentation.
REFINEMENT_SYSTEM_PROMPT = build_refinement_system_prompt()
SYNTAX_REPAIR_SYSTEM_PROMPT = build_syntax_repair_system_prompt()
