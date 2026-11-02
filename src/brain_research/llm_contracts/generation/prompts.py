"""Prompt templates and builders for Alpha Formula Generation (ADR-205).

Adheres strictly to LLM_PROMPT_RULES.md:
- 100% Pure Standard English
- Zero hardcoded sample alphas or prompt priming
- Dynamic catalog operators, datafields, and policy thresholds
"""

from __future__ import annotations

import json
from typing import Any

from brain_research.llm_contracts.constraints import (
    GENERATION_DIVERSITY,
    OBJECTIVE_HIERARCHY,
    POLARITY_CONVENTION,
    SEMANTIC_PRINCIPLES,
    render_expression_constraints,
    render_output_contract,
    render_platform_checks,
    render_policy_requirements,
)
from brain_research.llm_contracts.generation.schemas import AlphaGenerationInput

GENERATION_ROLE = (
    "You are a WorldQuant BRAIN quantitative alpha researcher. Translate the given economic "
    "hypothesis into distinct FASTEXPR alpha expressions using only catalog-resolved operators "
    "and datafields."
)

GENERATION_OUTPUT_CONTRACT = render_output_contract(
    "Keys: 'hypothesis' (concise testable statement) and 'candidates' (array of objects; each has "
    "'expression' plus optional 'rationale'). "
    "Also echo 'hypothesis_id', 'lineage_id' and 'context_snapshot_hash' exactly as given in the "
    "identity block of the user message."
)


def build_generation_system_prompt(payload: AlphaGenerationInput) -> str:
    """Single system prompt for alpha generation; every number is injected, none is typed here."""
    if payload.system_prompt:
        return payload.system_prompt
    sections = [
        GENERATION_ROLE,
        f"Return 1 to {payload.max_candidates} valid, distinct expressions.",
        GENERATION_OUTPUT_CONTRACT,
        OBJECTIVE_HIERARCHY,
        render_policy_requirements(payload.policy),
        render_platform_checks(payload.policy, payload.market_delay),
        render_expression_constraints(payload.expression_constraints),
        SEMANTIC_PRINCIPLES,
        POLARITY_CONVENTION,
        GENERATION_DIVERSITY,
    ]
    catalog_lines = []
    if payload.operator_categories:
        catalog_lines.append(
            f"- Available Operator Categories: {', '.join(payload.operator_categories)}"
        )
    if payload.field_categories:
        catalog_lines.append(
            f"- Available Field Categories: {', '.join(payload.field_categories)}"
        )
    if catalog_lines:
        sections.append("CATALOG METADATA:\n" + "\n".join(catalog_lines))
    if payload.research_context:
        sections.append(payload.research_context)
    return "\n\n".join(sections)


def _polarity_directive(direction: str) -> str:
    if direction == "NEGATIVE":
        return (
            "TRADE POLARITY: Expected Direction = NEGATIVE. Assets with HIGHER factor values must "
            "receive LOWER algebraic scores (short priority)."
        )
    if direction == "NEUTRAL":
        return (
            "TRADE POLARITY: Expected Direction = NEUTRAL. Formulate relative dislocation or "
            "symmetric dispersion."
        )
    return (
        "TRADE POLARITY: Expected Direction = POSITIVE. Assets with HIGHER factor values must "
        "receive HIGHER algebraic scores (long priority)."
    )


def build_generation_user_prompt(payload: AlphaGenerationInput) -> str:
    """Build technical English user prompt from structured AlphaGenerationInput."""
    polarity_rule = _polarity_directive(payload.expected_direction)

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
        # Typed context stays attached to a compiled prompt so identity, field metadata and
        # the explicit allowed lists reach the model even when the prose context omits them.
        return (
            f"{payload.user_prompt}\n\nTyped execution context:\n"
            f"{json.dumps(user_payload, sort_keys=True)}"
        )

    return (
        f"Generate up to {payload.max_candidates} distinct FASTEXPR expressions for the following hypothesis context:\n"
        f"{json.dumps(user_payload, indent=2)}\n\n"
        f"{polarity_rule}\n\n"
        "Return the candidates as specified in the output contract."
    )


# Default prompt (no policy, no catalog metadata) for linting and documentation.
GENERATION_SYSTEM_PROMPT = build_generation_system_prompt(
    AlphaGenerationInput(hypothesis_statement="")
)
