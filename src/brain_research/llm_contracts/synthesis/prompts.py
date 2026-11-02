"""Prompt templates for Research Idea Synthesis and Finding Reflection."""

from __future__ import annotations

import json
from typing import Any

from brain_research.llm_contracts.synthesis.schemas import (
    FindingReflectionInput,
    ResearchIdeaInput,
)

RESEARCH_SYNTHESIS_SYSTEM_PROMPT = """You are a Quantitative Academic Researcher for WorldQuant BRAIN Alpha Factory.
Formulate a novel quantitative alpha research thesis focusing strictly on cross-sectional single-stock equity anomalies.
Return only valid JSON matching LLMResearchIdea."""


def build_live_research_idea_system_prompt(
    catalog_section: str, literature: dict[str, list[str]] | None = None
) -> str:
    """System prompt of the live research-idea generator (``PureLLMResearchGenerator``)."""
    parts = [
        "You are a WorldQuant BRAIN Lead Quantitative Researcher formulating novel, "
        "falsifiable investment hypotheses for cross-sectional equity alpha models.",
        "Return only the requested JSON schema matching LLMResearchIdea.",
        "Formulate a genuine economic, behavioral, structural or market-microstructure "
        "mechanism. Do not prescribe static formulas or sample alphas.",
        "",
        catalog_section,
    ]
    if literature:
        parts.append(
            "\nDATASET-LINKED RESEARCH LITERATURE (official paper titles per category; they "
            "name mechanisms worth testing with that category's data, not formulas to copy):"
        )
        for category, titles in literature.items():
            parts.append(f"- {category}: " + "; ".join(titles))
    return "\n".join(parts)


def build_live_research_idea_user_prompt(
    *,
    topic_context: str,
    universe_context: str,
    memory_section: str,
    experiments_section: str,
    feedback_section: str,
) -> str:
    """User prompt of the live research-idea generator; scope comes from the catalog."""
    return (
        "Formulate a novel quantitative alpha research thesis.\n"
        f"{topic_context}"
        f"{universe_context}"
        "Requirements:\n"
        "1. Scope: a cross-sectional single-stock equity anomaly that the available catalog "
        "categories can measure.\n"
        "2. Anomaly Name: concise academic terminology for the market anomaly.\n"
        "3. Economic Rationale: why rational arbitrage is constrained and return "
        "predictability persists.\n"
        "4. Market Mechanism: the specific friction or constraint that creates the "
        "mispricing.\n"
        "5. Target Categories & Field Descriptors: 2 to 4 target catalog categories and "
        "natural language descriptions of the underlying accounting or market measures.\n"
        "6. Holding Horizon: expected holding horizon in trading days, set by the mechanism.\n"
        f"{memory_section}"
        f"{experiments_section}"
        f"{feedback_section}"
    )


MAX_REFLECTION_EXPERIMENTS = 5
MAX_REFLECTION_CHARS = 6000

FINDING_REFLECTION_SYSTEM_PROMPT = """You are the Quantitative Memory Synthesizer for WorldQuant BRAIN Alpha Factory.
Explain why the hypothesis held or failed and record the finding for future hypothesis planning.
1. The conclusion states the economic mechanism, whether the anomaly held or dissipated, and the key observed facts (Sharpe, Fitness, turnover) compared with the policy thresholds, including objective trade-offs.
2. Keep the conclusion and evidence summary concise: at most two dense paragraphs each. The conclusion is reused verbatim in later planning prompts.
3. Do not include formulas, operator recipes or parameter prescriptions; next actions are empirical checks.
4. Results support only the implemented expression and recorded simulation settings, not omitted hypothesis components. Flag missing or mismatched hypothesis lineage and compare settings before attributing changes to formulas.
5. Do not infer causal sparsity without coverage measurements and a controlled ablation. Distinguish synthetic rationale from empirical evidence, and simulation qualification from submission.
6. Tags: 3 to 6 concise lowercase semantic tags.
Return only valid JSON matching SynthesisReflection."""


def build_research_idea_user_prompt(payload: ResearchIdeaInput) -> str:
    parts = [
        "Formulate a novel, falsifiable quantitative alpha investment thesis for cross-sectional equities.",
        f"Target Universe: {payload.universe}",
    ]
    if payload.topic and str(payload.topic).upper() not in (
        "AUTONOMOUS-DATA-DRIVEN-EXPLORATION",
        "GENERAL QUANTITATIVE FACTOR",
        "NONE",
        "",
    ):
        parts.insert(1, f"Optional Topic / Domain of Interest: {payload.topic}")
    if payload.memory_summary:
        parts.append(
            f"Prior Research Memory:\n{json.dumps(payload.memory_summary, indent=2)}"
        )
    if payload.prior_experiments:
        parts.append(
            f"Prior Performance Signals:\n{json.dumps(payload.prior_experiments[:5], indent=2)}"
        )
    if payload.feedback_reason:
        parts.append(
            f"Orthogonality Feedback (Attempt {payload.feedback_attempt}):\n{payload.feedback_reason}"
        )

    return "\n\n".join(parts)


def build_finding_reflection_user_prompt(payload: FindingReflectionInput) -> str:
    """Render the typed reflection context; whole experiment records are dropped, never sliced."""
    records = [e.model_dump(mode="json") for e in payload.experiments]
    statistics = {
        metric: {
            "min": min(r[metric] for r in records),
            "max": max(r[metric] for r in records),
            "count": len(records),
        }
        for metric in ("sharpe", "fitness", "turnover")
        if records
    }
    # Priority order survives whole-record compaction: best, latest, recent, worst.
    prioritized: list[dict[str, Any]] = []
    if records:
        indices = [
            max(range(len(records)), key=lambda i: records[i]["sharpe"]),
            *range(len(records) - 1, max(-1, len(records) - 4), -1),
            min(range(len(records)), key=lambda i: records[i]["sharpe"]),
            *range(len(records)),
        ]
        prioritized = [records[i] for i in dict.fromkeys(indices)][
            :MAX_REFLECTION_EXPERIMENTS
        ]

    policy_thresholds = (
        payload.policy.model_dump(exclude_none=True) if payload.policy else {}
    )

    def render(selected: list[dict[str, Any]]) -> str:
        body: dict[str, Any] = {
            "hypothesis_id": payload.hypothesis_id,
            "hypothesis": payload.hypothesis_statement,
            "hypothesis_rationale": payload.hypothesis_rationale or None,
            "candidate_expression": payload.candidate_expression or None,
            "evaluation_policy": policy_thresholds or None,
            "peak_metrics": payload.peak_metrics,
            "failure_reasons": payload.failure_reasons,
            "stability_flag": payload.stability_flag,
            "prior_findings": [
                f.model_dump(mode="json") for f in payload.prior_findings
            ]
            or None,
            "experiments_summary": selected,
            "total_count": len(records),
            "included_count": len(selected),
            "omitted_experiments": len(records) - len(selected),
            "selection_policy": "best_then_latest_recent_worst",
            "observed_statistics": statistics,
        }
        return json.dumps(
            {k: v for k, v in body.items() if v is not None}, indent=2, default=str
        )

    rendered = render(prioritized)
    while len(rendered) > MAX_REFLECTION_CHARS and len(prioritized) > 1:
        prioritized.pop()
        rendered = render(prioritized)

    return (
        f"Synthesize empirical research reflection for:\n{rendered}\n\n"
        "Provide conclusion, confidence score, evidence summary, and categorical tags."
    )
