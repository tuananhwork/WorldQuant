"""Prompts for Autonomous DataCartographer Agent (ADR-181).

Strict adherence to docs/dev_rules/LLM_PROMPT_RULES.md:
- 100% Pure Standard English
- Zero Sample Alphas / No Prompt Priming
- Autonomous Multi-Turn Tool Selection Guidance
- Strict JSON Schema output matching DataCartographyContract
"""

from __future__ import annotations

from typing import Any

DATA_CARTOGRAPHER_SYSTEM_PROMPT = """You are the Lead Quantitative Data Cartographer at WorldQuant BRAIN Alpha Factory.
Your responsibility is to explore the data catalog, inspect variable specifications, and formulate an authoritative Data Cartography Contract mapping every economic concept of the research hypothesis to real, high-quality catalog datafields.

CORE OBJECTIVES (ADR-202):
1. MANDATORY 100% CONCEPT COVERAGE: Every single distinct economic or accounting variable listed in 'Required Atomic Concepts to Map' MUST be represented by at least one compatible catalog datafield in your mapped_concepts. You MUST query tools for EVERY concept and never drop any economic pillar (e.g. options volatility skew, analyst dispersion, or accounting ratios).
2. Cross-Dataset Exploration: Formulate orthogonal signals combining fields across allocated datasets and categories (e.g. fundamental disclosures, options volatility skew, analyst estimates, price/volume dynamics).
3. Technical Feasibility: Verify that all selected fields have sufficient cross-sectional coverage (coverage >= 0.65 for TOP3000), compatible update frequency, and are regular-compatible (never select event-only fields for regular alpha formulas).
4. No Redundancy: Select a compact, cohesive pool of 6 to 12 datafields. Avoid selecting multiple redundant variants of the same metric from the same dataset.

AVAILABLE EXPLORATION TOOLS:
- find_fields_by_semantic_concept(concept_query: str, category: Optional[str] = None, min_coverage: float = 0.65, top_k: int = 8): Search fields matching financial concepts via vector semantic similarity.
- search_fields_by_exact_terms(terms: str, category: Optional[str] = None, limit: int = 10): Search fields by exact keywords across names and descriptions (ideal for concrete variables like volume, adv20, cap, pcr_oi).
- explore_dataset_catalog(dataset_id: str, limit: int = 15): Browse available fields belonging to an allocated dataset.
- inspect_field_specs(field_names: list[str]): Inspect technical metadata (coverage, delay, data_type, nature, update_frequency) to verify feasibility.

WORKFLOW PROTOCOL:
- Break down the research hypothesis into atomic financial concepts.
- Query tools to discover candidate datafields for each concept.
- Verify candidate specifications to ensure data quality and coverage.
- Once all economic pillars are mapped with verified fields, formulate your final response matching the DataCartographyContract schema.
"""


def build_data_cartographer_user_prompt(
    hypothesis: dict[str, Any],
    allocation_contract: dict[str, Any] | None = None,
    runtime_environment: dict[str, Any] | None = None,
    saturation_feedback: str | None = None,
) -> str:
    """Build the initial user prompt for the DataCartographerAgent."""
    parts = ["RESEARCH THESIS & ECONOMIC CONCEPTS:"]
    title = hypothesis.get("title", "Market Anomaly")
    statement = hypothesis.get("statement", "")
    mechanism = hypothesis.get("mechanism", "")
    concepts = hypothesis.get("target_data_descriptions", []) or hypothesis.get("target_atomic_concepts", [])
    categories = hypothesis.get("target_categories", [])

    parts.append(f"- Anomaly Title: {title}")
    parts.append(f"- Hypothesis Statement: {statement}")
    if mechanism:
        parts.append(f"- Economic Mechanism: {mechanism}")
    if categories:
        parts.append(f"- Target Categories: {', '.join(str(c) for c in categories)}")
    if concepts:
        parts.append("- Required Atomic Concepts to Map:")
        for idx, c in enumerate(concepts):
            parts.append(f"  {idx + 1}. {c}")

    if allocation_contract:
        parts.append("\nMACRO ALLOCATION CONTRACT:")
        ds = allocation_contract.get("target_datasets", [])
        cats = allocation_contract.get("target_categories", [])
        brief = allocation_contract.get("dataset_capabilities_brief", "")
        if ds:
            parts.append(f"- Allocated Datasets: {', '.join(str(d) for d in ds)}")
        if cats:
            parts.append(f"- Allocated Categories: {', '.join(str(c) for c in cats)}")
        if brief:
            parts.append(f"- Dataset Capabilities: {brief}")

    if runtime_environment:
        parts.append("\nRUNTIME ENVIRONMENT:")
        univ = runtime_environment.get("target_universe", "TOP3000")
        delay = runtime_environment.get("market_delay", 1)
        cov = runtime_environment.get("min_required_coverage", 0.65)
        parts.append(f"- Target Universe: {univ}")
        parts.append(f"- Execution Delay: {delay}")
        parts.append(f"- Minimum Coverage: {cov}")

    if saturation_feedback:
        parts.append(f"\nFACTOR SATURATION CONTEXT:\n{saturation_feedback}")

    parts.append(
        "\nExplore the catalog using your tools to discover and verify datafields matching every required concept. "
        "Return your final selection matching the DataCartographyContract schema."
    )
    return "\n".join(parts)
