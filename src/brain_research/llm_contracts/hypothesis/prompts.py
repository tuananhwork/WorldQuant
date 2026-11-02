"""Prompt templates for Hypothesis Formulation and Pivot Tasks."""

from __future__ import annotations

from brain_research.llm_contracts.hypothesis.schemas import (
    HypothesisFormulation,
    HypothesisInput,
)

# Identity fields the system fills in; the model never writes them.
_SYSTEM_OWNED_FIELDS = frozenset({"lineage_id", "context_snapshot_hash"})

HYPOTHESIS_SYSTEM_PROMPT = """You are the Lead Quantitative Theorist for WorldQuant BRAIN Alpha Factory.
Formulate falsifiable, economically grounded alpha research hypotheses for cross-sectional equities that can be tested with catalog data.

Rules:
1. State an explicit, testable economic or behavioral mechanism; name the market friction, information asymmetry or constraint that creates the mispricing.
2. Give 2 to 4 quantitative falsification criteria expressed against the evaluation policy supplied in the user message.
3. Identify the catalog categories and natural-language descriptors of the underlying economic measures; do not invent datafield names.
4. Give the expected direction and preserve the source holding horizon. Lookback windows are not the holding horizon. If holding_horizon_days differs from the target holding horizon, provide a non-empty horizon_change_reason that explains the economic necessity.
5. Synthetic claims are unverified hypotheses, not empirical demonstrations. Label any added conditioning mechanism as a new unverified assumption unless independent evidence supports it.
Return one JSON object with a 'hypotheses' array; each item follows the HypothesisFormulation schema delivered with the request."""


def build_hypothesis_user_prompt(payload: HypothesisInput) -> str:
    if payload.custom_user_prompt:
        return payload.custom_user_prompt
    parts = [
        f"Target Universe: {payload.target_universe} ({payload.target_region})",
        f"Target Holding Horizon: {payload.target_holding_horizon_days} trading days (preserve source horizon; justify any change explicitly and distinguish transformation lookbacks)",
        payload.claims_context,
        payload.allocation_context,
        payload.policy_context,
        payload.historical_memory_context,
        f"Available Platform Categories: {', '.join(payload.available_catalog_categories)}",
        payload.catalog_anchors_context,
    ]

    if payload.is_pivot and payload.falsified_hypothesis_details:
        falsified = payload.falsified_hypothesis_details
        parts.append(
            "PREVIOUS HYPOTHESIS FALSIFIED / REJECTED:\n"
            f"- Statement: {falsified.get('statement', 'N/A')}\n"
            f"- Mechanism: {falsified.get('mechanism', 'N/A')}\n"
            f"- Falsification Criteria: {falsified.get('criteria', 'N/A')}"
        )
        if payload.diagnostic_feedback:
            parts.append(f"Diagnostic Feedback: {payload.diagnostic_feedback}")
        parts.append(
            "MANDATE: The prior hypothesis was rejected under empirical simulation. "
            "Formulate a novel, orthogonal hypothesis exploring an alternative economic mechanism "
            "that resolves prior failure modes.\n\n"
            "Formulate 2 to 3 distinct hypotheses exploring novel market anomalies."
        )
    else:
        active_domain = payload.category
        topic_info = (
            f"Focus Topic / Domain of Interest: {active_domain}\n\n"
            if active_domain
            and active_domain.upper()
            not in (
                "AUTONOMOUS-DATA-DRIVEN-EXPLORATION",
                "GENERAL QUANTITATIVE FACTOR",
                "NONE",
                "",
            )
            else ""
        )
        parts.append(
            f"{topic_info}"
            "Formulate 2 to 3 distinct, falsifiable hypotheses based on economic mechanisms or behavioral anomalies."
        )

    return "\n\n".join(p for p in parts if p.strip())


def _output_keys() -> str:
    return ", ".join(
        name
        for name in HypothesisFormulation.model_fields
        if name not in _SYSTEM_OWNED_FIELDS
    )


def build_planner_system_prompt(
    *,
    pivot: bool,
    universe: str,
    region: str,
    catalog_categories: list[str],
    catalog_intents: list[str],
) -> str:
    """System prompt of the live hypothesis planner (initial and pivot formulation).

    Every domain list is the active catalog's; no topic, ratio vocabulary or banned-domain
    list is typed here (LLM_PROMPT_RULES principles 2-4, ADR-220).
    """
    categories = ", ".join(catalog_categories) or "unspecified"
    intents = ", ".join(catalog_intents) or "unspecified"
    situation = (
        "The previous hypothesis was rejected under simulation; formulate hypotheses on an "
        "alternative economic mechanism that the diagnostic feedback does not already rule out."
        if pivot
        else "Formulate hypotheses that preserve the economic mechanism of the evidence dossier."
    )
    return "\n".join(
        [
            "You are the Lead Quantitative Theorist for WorldQuant BRAIN Alpha Factory. "
            "Formulate falsifiable, economically grounded hypotheses for cross-sectional "
            f"equities in {universe} ({region}).",
            situation,
            "RULES:",
            "1. Name the market friction, information asymmetry or behavioral constraint that "
            "creates the mispricing, give a directional thesis and a holding horizon in days.",
            "2. Use only the evidence supplied in the user message; separate sourced evidence "
            "from assumptions and cite at least one supporting claim id when claims are given.",
            "3. Falsification criteria refer only to the active policy thresholds supplied in "
            "the user message.",
            f"4. target_categories come only from the available dataset categories: {categories}. "
            "Do not use data sources outside them, and do not use market-wide series as "
            "single-stock features.",
            f"5. target_intents come only from the catalog-backed intents: {intents}. Give 2 to 6 "
            "(at most 8); when a concept is unavailable, use a broader listed intent and state "
            "that proxy assumption. Use conceptual data intents only; field selection must "
            "be resolved later through the active catalog.",
            "6. target_concepts: each item describes exactly one financial variable or "
            "accounting concept in plain English; never combine variables in one item.",
            "7. Each hypothesis must be distinct from, and orthogonal to, the prior hypotheses "
            "listed in the user message.",
            "8. Target the active universe only; do not cite other universes or indices.",
            "OUTPUT: one JSON object, no Markdown, with a top-level 'hypotheses' list of 2 to 3 "
            f"distinct hypothesis objects with exactly these keys: {_output_keys()}. "
            "expected_direction is positive, negative or null.",
        ]
    )


def build_pivot_user_prompt(
    *,
    universe: str,
    region: str,
    claims_context: str,
    allocation_context: str,
    policy_context: str,
    historical_memory_context: str,
    catalog_categories: list[str],
    previous_statement: str,
    previous_mechanism: str,
    previous_criteria: str,
    diagnostic_lines: list[str],
) -> str:
    """User prompt of a pivot after a falsified hypothesis."""
    diagnostics = ("\n" + "\n".join(diagnostic_lines)) if diagnostic_lines else ""
    return (
        f"Target Universe: {universe} ({region})\n"
        f"{claims_context}"
        f"{allocation_context}"
        f"{policy_context}\n"
        f"{historical_memory_context}"
        f"Available Platform Categories: {', '.join(catalog_categories)}\n\n"
        "PREVIOUS HYPOTHESIS FALSIFIED / REJECTED:\n"
        f"- Statement: {previous_statement}\n"
        f"- Mechanism: {previous_mechanism}\n"
        f"- Falsification Criteria: {previous_criteria}"
        f"{diagnostics}\n\n"
        "Formulate hypotheses on an alternative economic mechanism that addresses the "
        "diagnostic feedback above.\n\n"
    )


def build_continuation_user_prompt(
    *,
    anomaly_name: str,
    allocation_context: str,
    historical_memory_context: str,
    catalog_intents: list[str],
    claims_summary: str,
    policy_context: str,
    prior_hypotheses: list[str],
) -> str:
    """User prompt of an initial or continuation formulation from an evidence dossier."""
    prior = (
        "\nPrior / Existing Hypotheses (DO NOT REPEAT THESE MECHANISMS):\n"
        + "\n".join(f"- {h}" for h in prior_hypotheses)
        + "\n"
        if prior_hypotheses
        else ""
    )
    return (
        f"Research Topic / Anomaly: {anomaly_name}\n"
        f"{allocation_context}"
        f"{historical_memory_context}"
        f"Catalog-backed intent choices: {', '.join(catalog_intents) or 'unspecified'}\n\n"
        "Evidence Dossier (use exact source claim IDs; justify any source-horizon change "
        f"with horizon_change_reason): {claims_summary}\n"
        f"{policy_context}\n"
        f"{prior}"
        "Preserve the dossier's economic mechanism, cite at least one supporting claim ID, "
        "and return JSON only."
    )
