"""Prompts for Autonomous DataCartographer Agent (ADR-181).

Strict adherence to docs/dev_rules/LLM_PROMPT_RULES.md:
- 100% Pure Standard English
- Zero Sample Alphas / No Prompt Priming
- Autonomous Multi-Turn Tool Selection Guidance
- Strict JSON Schema output matching DataCartographyContract
"""

from __future__ import annotations

from typing import Any

from brain_research.llm_contracts.cartography.prompts import (
    CARTOGRAPHY_SYSTEM_PROMPT,
    DATA_CARTOGRAPHER_SYSTEM_PROMPT,
)

__all__ = [
    "CARTOGRAPHY_SYSTEM_PROMPT",
    "DATA_CARTOGRAPHER_SYSTEM_PROMPT",
    "build_data_cartographer_user_prompt",
]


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
    concepts = hypothesis.get("target_data_descriptions", []) or hypothesis.get(
        "target_atomic_concepts", []
    )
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
