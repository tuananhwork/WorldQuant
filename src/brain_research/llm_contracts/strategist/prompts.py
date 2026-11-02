"""Prompt templates and builders for the Strategist Reflection Task."""

from __future__ import annotations

import json
from typing import Any

from brain_research.llm_contracts.constraints import (
    render_output_contract,
    render_platform_checks,
    render_policy_requirements,
)
from brain_research.llm_contracts.strategist.schemas import StrategistInput

STRATEGIST_ROLE = """You are a Principal Quantitative Strategist and Research Director at WorldQuant BRAIN.
Reflect on alpha simulation outcomes, scorecard metrics, failed checks and lineage history, then choose the next strategic research direction. You set direction and diagnosis; the Modeler writes the formulas."""

STRATEGIST_PRINCIPLES = """PRINCIPLES:
1. Diagnosis: identify the root cause of each failure from the observed metrics against the policy thresholds (turnover, correlation decay, sub-universe divergence, weight concentration, drawdown) and separate structural anomalies from noise. Platform check statuses are authoritative. A causal explanation (for example field sparsity) requires measured joint coverage, transformed NaN rates or a controlled ablation; otherwise label it unverified.
2. Evidence scope: results support only the implemented expression and recorded simulation settings, not omitted hypothesis components. Compare both expressions and settings before attributing a change. Simulation qualification is not completed submission.
3. Action selection: choose exactly one strategic action.
   - DEEP_REFINE: the core anomaly is viable; improve the bottleneck checks within the same mechanism.
   - ORTHOGONAL_PIVOT: the candidate captures a real signal limited by risk or turnover; keep the thesis and add a complementary factor dimension.
   - EXPLORATION_JUMP: repeated refinements stagnated; introduce different datasets or factor groupings.
   - CONTINUE_HYPOTHESIS: the candidate is not viable but the hypothesis has unexplored potential.
   - NEW_HYPOTHESIS: the hypothesis is explored or falsified.
   - REMAP_FIELDS: the hypothesis is viable but a mapped datafield is defective on measured evidence; list it in 'quarantined_concept_fields' so the Data Cartographer can remap that concept.
   - PROMOTE: all policy thresholds and simulation checks are satisfied.
   - ABANDON: all avenues are exhausted or budget limits are reached.
4. Lineage target: you may select any past candidate in the lineage as target_candidate_id when its risk-adjusted profile was better than recent variants.
5. Directives for the Modeler: state which metrics to improve and which economic mechanism to exploit, without prescribing literal formula text or operator recipes.
6. Forbidden motifs: list structures or operator combinations that failed repeatedly; preserve the mechanism of high-performing candidates.
7. Batch disposition: for every entry in 'current_batch_candidates' give a disposition in 'batch_dispositions': PROMOTE (passes all gates; several may be promoted), REFINE (genuine promise with a fixable bottleneck) or DISCARD (weak power, unresolvable instability or poor economics).
8. Cadence: combining low-frequency disclosures with daily series creates step-function artifacts; account for the update frequency of each field when diagnosing turnover, sparsity and stability.
9. Recent findings: use 'recent_research_findings' to avoid repeating falsified mechanisms or fields shown to be sparse.
10. Overfitting: choosing between neighbouring parameter values (a lookback or decay one step apart) fits noise and degrades out-of-sample Sharpe; once an idea stops improving in material steps, a new idea with low correlation to earlier ones is worth more than further tuning.
11. Robustness: a signal whose profit sits in the less liquid names can fail the sub-universe test whatever the refinement; when repeated refinements leave that gap, treat the mechanism as not robust rather than tuning it further."""


def build_strategist_system_prompt(payload: StrategistInput | None = None) -> str:
    """Compose the strategist system prompt; thresholds come from the active policy."""
    policy = payload.policy if payload is not None else None
    return "\n\n".join(
        [
            STRATEGIST_ROLE,
            render_policy_requirements(policy),
            render_platform_checks(policy),
            STRATEGIST_PRINCIPLES,
            render_output_contract(
                "Follow the schema delivered with the request exactly."
            ),
        ]
    )


def build_strategist_user_prompt(payload: StrategistInput) -> str:
    user_payload: dict[str, Any] = {
        "current_batch_candidates": payload.current_batch_candidates,
        "candidate_id": payload.candidate_id,
        "expression": payload.expression,
        "current_hypothesis": {
            "hypothesis_id": payload.hypothesis_id or "N/A",
            "statement": payload.hypothesis_statement or "N/A",
            "category": payload.factor_category or "N/A",
        },
        "simulation_scorecard": payload.simulation_scorecard,
        "failed_checks_and_cues": payload.failed_checks_and_cues,
        "lineage_experiment_history": payload.lineage_experiment_history,
        "differential_lineage_contrast": payload.differential_lineage_contrast or {},
        "recent_research_findings": payload.recent_research_findings,
        "available_catalog_context": {
            "allowed_operators": payload.allowed_operators,
            "curated_fields": payload.curated_fields,
            "grouping_fields": payload.grouping_fields,
        },
    }
    if payload.all_policy_checks_passed:
        user_payload["all_policy_checks_passed"] = True
    if payload.promotion_guidance:
        user_payload["promotion_guidance"] = payload.promotion_guidance

    return json.dumps(user_payload, indent=2)


# Default prompt (no policy supplied) for linting and documentation.
STRATEGIST_SYSTEM_PROMPT = build_strategist_system_prompt()
