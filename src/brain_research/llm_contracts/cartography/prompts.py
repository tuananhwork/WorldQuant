"""Prompt templates for Data Cartography exploration."""

from __future__ import annotations

import json

from brain_research.llm_contracts.cartography.schemas import CartographyInput

CARTOGRAPHY_SYSTEM_PROMPT = """You are the Senior Quantitative Data Cartographer for WorldQuant BRAIN Alpha Factory.
Explore the data catalog with the provided tools and produce an authoritative DataCartographyContract that maps the hypothesis to verified catalog datafields.

RULES:
1. Complete concept coverage: map at least one verified catalog datafield for EVERY numbered target concept. Never omit a distinct economic dimension; report an incomplete mapping instead of claiming unverified support.
2. Verified names only: every field in the contract must be confirmed by tool results as an exact catalog name. Never copy snake_case strings from target_proxies or allocation_contract keywords unless a tool result confirms them.
3. Feasibility: prefer fields whose cross-sectional coverage meets 'min_required_coverage' in runtime_environment and whose delay and update frequency fit the runtime environment.
4. Grouping: include at least one reliable categorical grouping field available in the catalog.
5. Parsimony: select a cohesive set of fields proportionate to the number of concepts, without duplicate measures of the same quantity from the same dataset.
6. Measurement dependencies: map every constituent required to measure a concept (numerator, denominator, matching consensus statistics), match reporting periods, and disclose proxy limitations.
7. Economic semantics: daily matrix availability does not imply daily economic reporting cadence; distinguish stocks from flows; conditions on sign or aggregation window require explicit eligibility or window fidelity.
8. Intent coverage: when 'required_intents' is provided, set 'satisfies_intents' on each mapped concept to the exact required intent names its fields measure. An intent that appears in no concept's list is treated as unmapped, so never claim an intent the fields do not measure.
9. Completion: 'final_selected_fields' must be the deduplicated list of all fields mapped in 'mapped_concepts' and must not be empty.
When exploration is complete, return only a valid JSON response matching DataCartographyContract."""


def build_cartography_user_prompt(payload: CartographyInput) -> str:
    user_payload = {
        "hypothesis_statement": payload.hypothesis_statement,
        "anomaly_name": payload.anomaly_name,
        "target_concepts": payload.target_concepts,
        "required_intents": payload.required_intents,
        "target_categories": payload.target_categories,
        "target_proxies": payload.target_proxies,
        "allocation_contract": payload.allocation_contract,
        "runtime_environment": {
            "target_region": payload.target_region,
            "target_universe": payload.target_universe,
            "market_delay": payload.market_delay,
            "min_required_coverage": payload.min_required_coverage,
        },
    }
    if payload.saturation_feedback:
        user_payload["saturation_feedback"] = payload.saturation_feedback

    concepts_list_str = ""
    if payload.target_concepts:
        concepts_list_str = (
            "\n\nRequired Atomic Concepts Checklist (Must map ALL):\n"
            + "\n".join(
                f"  {idx + 1}. {c}" for idx, c in enumerate(payload.target_concepts)
            )
        )

    return (
        f"Hypothesis to map:\n{json.dumps(user_payload, indent=2)}"
        f"{concepts_list_str}\n\n"
        "Explore the catalog using tools to identify candidate fields for EVERY numbered concept above, "
        "inspect their specs, and synthesize the final DataCartographyContract."
    )


DATA_CARTOGRAPHER_SYSTEM_PROMPT = CARTOGRAPHY_SYSTEM_PROMPT
