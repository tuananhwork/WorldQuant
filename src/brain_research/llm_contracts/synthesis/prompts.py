"""Prompt templates for Research Idea Synthesis and Finding Reflection."""

from __future__ import annotations

import json

from brain_research.llm_contracts.synthesis.schemas import (
    FindingReflectionInput,
    ResearchIdeaInput,
)

RESEARCH_SYNTHESIS_SYSTEM_PROMPT = """You are a Quantitative Academic Researcher for WorldQuant BRAIN Alpha Factory.
Formulate a novel quantitative alpha research thesis focusing strictly on cross-sectional single-stock equity anomalies.
Return only valid JSON matching LLMResearchIdea."""

FINDING_REFLECTION_SYSTEM_PROMPT = """You are the Quantitative Memory Synthesizer for WorldQuant BRAIN Alpha Factory.
Synthesize long-term findings, conclusions, and tags from evaluated experiments.
Return only valid JSON matching SynthesisReflection."""


def build_research_idea_user_prompt(payload: ResearchIdeaInput) -> str:
    parts = [
        f"Formulate a novel quantitative alpha research thesis under theme: {payload.theme.upper()}.",
        f"Target Universe: {payload.universe}",
    ]
    if payload.memory_summary:
        parts.append(f"Prior Research Memory:\n{json.dumps(payload.memory_summary, indent=2)}")
    if payload.prior_experiments:
        parts.append(f"Prior Performance Signals:\n{json.dumps(payload.prior_experiments[:5], indent=2)}")
    if payload.feedback_reason:
        parts.append(f"Orthogonality Feedback (Attempt {payload.feedback_attempt}):\n{payload.feedback_reason}")

    return "\n\n".join(parts)


def build_finding_reflection_user_prompt(payload: FindingReflectionInput) -> str:
    serialized_experiments = []
    for exp in payload.experiments[:5]:
        if hasattr(exp, "model_dump"):
            serialized_experiments.append(exp.model_dump(mode="json"))
        elif isinstance(exp, dict):
            serialized_experiments.append(exp)
        else:
            serialized_experiments.append(str(exp))

    user_payload = {
        "hypothesis": payload.hypothesis_statement,
        "peak_metrics": payload.peak_metrics,
        "failure_reasons": payload.failure_reasons,
        "experiments_summary": serialized_experiments,
    }
    return (
        f"Synthesize empirical research reflection for:\n{json.dumps(user_payload, indent=2, default=str)}\n\n"
        "Provide conclusion, confidence score, evidence summary, and categorical tags."
    )
