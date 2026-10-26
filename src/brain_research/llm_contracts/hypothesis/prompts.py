"""Prompt templates for Hypothesis Formulation and Pivot Tasks."""

from __future__ import annotations

from brain_research.llm_contracts.hypothesis.schemas import HypothesisInput

HYPOTHESIS_SYSTEM_PROMPT = """You are the Lead Quantitative Theorist for WorldQuant BRAIN Alpha Factory.
Your duty is to formulate falsifiable, economically sound alpha research hypotheses.

Rules:
1. Focus strictly on cross-sectional equity anomalies verifiable using WorldQuant catalog data.
2. Formulate explicit, testable economic mechanisms (e.g. underreaction, liquidity friction, institutional flow constraints).
3. Specify 2 to 4 quantifiable falsification criteria with clear thresholds (e.g. Sharpe below hurdle, Turnover above policy limit).
4. Identify target catalog categories and natural language descriptors of the underlying economic measures.
5. Provide expected direction (positive or negative) and preserve the source holding horizon. If holding_horizon_days is changed from the target holding horizon, you MUST provide an explicit non-empty horizon_change_reason explaining the economic necessity of the shift. Lookback windows are not the holding horizon. Do not add conditioning mechanisms without identifying independent supporting evidence or labeling them as new unverified assumptions.
6. Synthetic LLM claims are unverified hypotheses, not empirical demonstrations; do not describe them as demonstrated by claim identifiers.
Return only valid JSON matching ResearchHypothesisBatch or HypothesisFormulation."""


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
