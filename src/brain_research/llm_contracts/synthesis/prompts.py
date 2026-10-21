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
Treat simulation results as evidence only for the implemented expression and recorded settings, not omitted hypothesis components.
Flag missing/mismatched hypothesis lineage. Do not infer causal sparsity without coverage measurements and controlled ablation.
Distinguish synthetic rationale from empirical evidence, simulation qualification from submission, and formula changes from setting changes.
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
    compact_exps: list[Any] = []
    for exp in payload.experiments:
        if hasattr(exp, "experiment_id"):
            metrics = getattr(exp, "metrics", {}) or {}
            compact_exps.append(
                {
                    "experiment_id": exp.experiment_id,
                    "expression": str(getattr(exp, "expression", "")),
                    "hypothesis_id": getattr(exp, "hypothesis_id", None),
                    "settings": getattr(
                        getattr(exp, "simulation", None), "settings", None
                    )
                    or getattr(exp, "settings", {}),
                    "sharpe": round(
                        float(
                            metrics.get("sharpe", getattr(exp, "sharpe", 0.0)) or 0.0
                        ),
                        2,
                    ),
                    "fitness": round(
                        float(
                            metrics.get("fitness", getattr(exp, "fitness", 0.0)) or 0.0
                        ),
                        2,
                    ),
                    "failed_checks": list(
                        getattr(
                            exp, "rejection_reasons", getattr(exp, "failed_checks", [])
                        )
                        or []
                    )[:3],
                }
            )
        elif isinstance(exp, dict):
            m = exp.get("metrics", {}) or {}
            compact_exps.append(
                {
                    "experiment_id": str(exp.get("experiment_id", "")),
                    "expression": str(exp.get("expression", "")),
                    "hypothesis_id": exp.get("hypothesis_id"),
                    "settings": exp.get("settings", {}),
                    "sharpe": round(
                        float(m.get("sharpe", exp.get("sharpe", 0.0)) or 0.0), 2
                    ),
                    "fitness": round(
                        float(m.get("fitness", exp.get("fitness", 0.0)) or 0.0), 2
                    ),
                    "failed_checks": list(
                        exp.get("rejection_reasons", exp.get("failed_checks", [])) or []
                    )[:3],
                }
            )
        else:
            compact_exps.append(str(exp)[:200])

    records = [record for record in compact_exps if isinstance(record, dict)]
    statistics = {
        metric: {"min": min(values), "max": max(values), "count": len(values)}
        for metric in ("sharpe", "fitness")
        if (values := [record[metric] for record in records])
    }
    # Priority order survives whole-record size compaction: best, latest, recent, worst.
    prioritized = []
    if records:
        indices = [
            max(range(len(records)), key=lambda i: records[i]["sharpe"]),
            *range(len(records) - 1, max(-1, len(records) - 4), -1),
            min(range(len(records)), key=lambda i: records[i]["sharpe"]),
            *range(len(records)),
        ]
        prioritized = [records[i] for i in dict.fromkeys(indices)][:5]
    compact_exps = prioritized
    user_payload: dict[str, Any] = {
        "hypothesis": payload.hypothesis_statement[:500],
        "candidate_expression": payload.candidate_expression or None,
        "peak_metrics": payload.peak_metrics,
        "failure_reasons": payload.failure_reasons[:5],
        "experiments_summary": compact_exps,
        "total_count": len(payload.experiments),
        "included_count": len(compact_exps),
        "omitted_experiments": len(payload.experiments) - len(compact_exps),
        "selection_policy": "best_then_latest_recent_worst",
        "observed_statistics": statistics,
    }
    clean_user_payload = {k: v for k, v in user_payload.items() if v is not None}
    # Reduce complete records, never slice JSON or an executable expression.
    rendered_json = json.dumps(clean_user_payload, indent=2, default=str)
    while len(rendered_json) > 6000 and len(compact_exps) > 1:
        compact_exps.pop()
        clean_user_payload["included_count"] = len(compact_exps)
        clean_user_payload["omitted_experiments"] = len(payload.experiments) - len(
            compact_exps
        )
        rendered_json = json.dumps(clean_user_payload, indent=2, default=str)

    return (
        f"Synthesize empirical research reflection for:\n{rendered_json}\n\n"
        "Provide conclusion, confidence score, evidence summary, and categorical tags."
    )
