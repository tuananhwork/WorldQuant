"""Prompt templates for Hypothesis Formulation and Pivot Tasks."""

from __future__ import annotations

from brain_research.llm_contracts.hypothesis.schemas import HypothesisInput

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
            "Formulate 1 to 3 distinct hypotheses exploring novel market anomalies."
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
            "Formulate 1 to 3 distinct, falsifiable hypotheses based on economic mechanisms or behavioral anomalies."
        )

    return "\n\n".join(p for p in parts if p.strip())
