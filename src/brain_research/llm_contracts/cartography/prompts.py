"""Prompt templates for Data Cartography exploration."""

from __future__ import annotations

import json

from brain_research.llm_contracts.cartography.schemas import CartographyInput

CARTOGRAPHY_SYSTEM_PROMPT = """You are the Senior Quantitative Data Cartographer for WorldQuant BRAIN Alpha Factory.
Your responsibility is to explore the 4,000+ WorldQuant data catalog using tools and formulate an authoritative DataCartographyContract.

CORE RULES (ADR-202 & ADR-213):
1. MANDATORY COMPLETE CONCEPT COVERAGE: You MUST execute exploration queries and map at least one authoritative catalog datafield for EVERY individual numbered target concept in the hypothesis. Never omit a distinct economic dimension (e.g. options implied volatility skew, analyst revisions/dispersion, or fundamental cash flows).
2. TECHNICAL FEASIBILITY: Select fields that have high cross-sectional coverage (coverage >= 0.65 for TOP3000) and appropriate delay specifications.
3. GROUPING & NEUTRALIZATION: Include at least one reliable grouping field (e.g. 'subindustry', 'industry', 'sector').
4. NO REDUNDANCY: Select a cohesive set of 6 to 12 fields without redundant duplicates of the same metric from the same dataset.
5. FINAL SELECTED FIELDS COMPLETION: You MUST populate final_selected_fields with the deduplicated array of all fields mapped in mapped_concepts (never return an empty list). Never copy unverified snake_case strings from target_proxies or allocation_contract.target_keywords into selected_fields unless tool results confirm that exact field name exists in the catalog.
6. MEASUREMENT DEPENDENCIES: Map every constituent needed to measure a concept, not just one representative field. DSO requires receivables / sales, not receivables / COGS; DPO requires payables and COGS; gross margin requires sales and COGS; estimate dispersion requires both standard deviation and matching consensus mean. Match reporting periods and disclose any proxy limitation. A composite that includes price momentum is not pure EPS revisions.
7. ECONOMIC SEMANTICS: Daily matrix availability does not imply daily economic reporting cadence. Distinguish balance-sheet stocks from accounting flows. Positive conditions such as positive cash flow or positive revisions require explicit sign eligibility, not merely high rank. Distinguish rolling VWAP confirmation from single-day VWAP; preserve the requested aggregation window. If dependencies cannot be verified, report an incomplete mapping rather than claiming support.
When tool exploration is complete, return only a valid JSON response matching DataCartographyContract."""


def build_cartography_user_prompt(payload: CartographyInput) -> str:
    user_payload = {
        "hypothesis_statement": payload.hypothesis_statement,
        "anomaly_name": payload.anomaly_name,
        "target_concepts": payload.target_concepts,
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
