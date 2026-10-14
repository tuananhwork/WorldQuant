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

FINDING_REFLECTION_SYSTEM_PROMPT = """You are the Quantitative Memory Synthesizer for WorldQuant BRAIN Alpha Factory.
Synthesize concise, actionable quantitative findings and technical directives from evaluated experiments.
Be concise: limit conclusion and evidence to at most 2 dense technical sentences each.
Return only valid JSON matching SynthesisReflection."""


def build_research_idea_user_prompt(payload: ResearchIdeaInput) -> str:
    parts = [
        "Formulate a novel, falsifiable quantitative alpha investment thesis for cross-sectional equities.",
        f"Target Universe: {payload.universe}",
    ]
    if payload.theme and str(payload.theme).upper() not in ("AUTONOMOUS-DATA-DRIVEN-EXPLORATION", "GENERAL QUANTITATIVE FACTOR", "NONE", ""):
        parts.insert(1, f"Optional Topic / Domain of Interest: {payload.theme}")
    if payload.memory_summary:
        parts.append(f"Prior Research Memory:\n{json.dumps(payload.memory_summary, indent=2)}")
    if payload.prior_experiments:
        parts.append(f"Prior Performance Signals:\n{json.dumps(payload.prior_experiments[:5], indent=2)}")
    if payload.feedback_reason:
        parts.append(f"Orthogonality Feedback (Attempt {payload.feedback_attempt}):\n{payload.feedback_reason}")

    return "\n\n".join(parts)


def build_finding_reflection_user_prompt(payload: FindingReflectionInput) -> str:
    compact_exps: list[Any] = []
    for exp in payload.experiments[:5]:
        if hasattr(exp, "experiment_id"):
            compact_exps.append(
                {
                    "experiment_id": exp.experiment_id,
                    "expression": str(getattr(exp, "expression", ""))[:200],
                    "sharpe": round(float(getattr(exp, "sharpe", 0.0)), 2),
                    "fitness": round(float(getattr(exp, "fitness", 0.0)), 2),
                    "failed_checks": list(getattr(exp, "failed_checks", []))[:3],
                }
            )
        elif isinstance(exp, dict):
            m = exp.get("metrics", {}) or {}
            compact_exps.append(
                {
                    "experiment_id": str(exp.get("experiment_id", "")),
                    "expression": str(exp.get("expression", ""))[:200],
                    "sharpe": round(float(m.get("sharpe", exp.get("sharpe", 0.0)) or 0.0), 2),
                    "fitness": round(float(m.get("fitness", exp.get("fitness", 0.0)) or 0.0), 2),
                    "failed_checks": list(exp.get("rejection_reasons", exp.get("failed_checks", [])) or [])[:3],
                }
            )
        else:
            compact_exps.append(str(exp)[:200])

    user_payload: dict[str, Any] = {
        "hypothesis": payload.hypothesis_statement[:500],
        "candidate_expression": payload.candidate_expression[:300] if payload.candidate_expression else None,
        "peak_metrics": payload.peak_metrics,
        "failure_reasons": payload.failure_reasons[:5],
        "experiments_summary": compact_exps,
    }
    clean_user_payload = {k: v for k, v in user_payload.items() if v is not None}
    rendered_json = json.dumps(clean_user_payload, indent=2, default=str)
    if len(rendered_json) > 2500:
        rendered_json = rendered_json[:2500] + "\n... [truncated]"

    return (
        f"Synthesize empirical research reflection for:\n{rendered_json}\n\n"
        "Provide conclusion, confidence score, evidence summary, and categorical tags."
    )
