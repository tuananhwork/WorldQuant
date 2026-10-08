"""Prompt templates for Data Cartography exploration."""

from __future__ import annotations

import json

from brain_research.llm_contracts.cartography.schemas import CartographyInput

CARTOGRAPHY_SYSTEM_PROMPT = """You are the Senior Quantitative Data Cartographer for WorldQuant BRAIN Alpha Factory.
Your responsibility is to explore the 4,000+ WorldQuant data catalog using tools and formulate an authoritative DataCartographyContract.

Rules:
1. Thoroughly map every distinct atomic concept of the hypothesis to valid, active catalog datafields.
2. Select fields that have high coverage (>= 0.70) and proper delay specifications.
3. Include at least one reliable grouping/neutralization field (e.g. 'subindustry', 'industry', 'sector').
4. Avoid redundant fields that express identical information.
When tool exploration is complete, return only a valid JSON response matching DataCartographyContract."""


def build_cartography_user_prompt(payload: CartographyInput) -> str:
    user_payload = {
        "hypothesis_statement": payload.hypothesis_statement,
        "anomaly_name": payload.anomaly_name,
        "target_concepts": payload.target_concepts,
        "target_categories": payload.target_categories,
        "target_proxies": payload.target_proxies,
        "allocation_contract": payload.allocation_contract,
    }
    if payload.saturation_feedback:
        user_payload["saturation_feedback"] = payload.saturation_feedback
    return (
        f"Hypothesis to map:\n{json.dumps(user_payload, indent=2)}\n\n"
        "Explore the catalog using tools to identify candidate fields, inspect their specs, "
        "and synthesize the final DataCartographyContract."
    )
