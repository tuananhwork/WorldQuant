"""Experiment analysis and structured research finding synthesis.

Transforms raw simulation and evaluation metrics into interpretable quantitative
evidence, failure classifications, and persistent ResearchFinding objects.
"""

from __future__ import annotations

import hashlib
from typing import Any

from pydantic import Field

from brain_research.domain.models import (
    Experiment,
    ResearchFinding,
    ResearchHypothesis,
    StrictModel,
    SubUniverseRiskSummary,
    utc_now,
)


class ExperimentAnalysisResult(StrictModel):
    """Interpreted outcome of one experiment in relation to its hypothesis."""

    experiment_id: str
    candidate_id: str
    hypothesis_id: str
    metrics: dict[str, float] = Field(default_factory=dict)
    passed: bool
    key_observations: list[str] = Field(default_factory=list)
    failure_modes: list[str] = Field(default_factory=list)
    trend_vs_parent: str = "initial"
    analysis_summary: str = ""


class ExperimentAnalyzer:
    """Quantitative analyzer evaluating experiment metrics against domain criteria."""

    def analyze(
        self,
        experiment: Experiment,
        *,
        prior_experiments: list[Experiment] | None = None,
        hypothesis: ResearchHypothesis | None = None,
    ) -> ExperimentAnalysisResult:
        metrics = experiment.metrics
        reasons = experiment.rejection_reasons
        passed = experiment.evaluation.passed if experiment.evaluation else False
        observations: list[str] = []
        failure_modes: list[str] = []

        sharpe = metrics.get("sharpe", 0.0)
        turnover = metrics.get("turnover", 0.0)
        fitness = metrics.get("fitness", 0.0)

        # 1. Classify metrics
        if sharpe >= 1.25:
            observations.append(
                f"Strong information ratio (Sharpe: {sharpe:.2f} >= 1.25)"
            )
        elif sharpe >= 0.8:
            observations.append(f"Moderate signal strength (Sharpe: {sharpe:.2f})")
        else:
            observations.append(f"Weak signal strength (Sharpe: {sharpe:.2f} < 0.80)")
            failure_modes.append("LOW_SHARPE")

        if turnover > 0.70:
            observations.append(f"High portfolio turnover ({turnover:.2f} > 0.70)")
            failure_modes.append("HIGH_TURNOVER")
        elif turnover > 0.0:
            observations.append(f"Acceptable turnover ({turnover:.2f} <= 0.70)")

        if fitness >= 1.0:
            observations.append(f"Good model fitness ({fitness:.2f} >= 1.0)")
        elif fitness > 0.0:
            observations.append(f"Sub-optimal fitness ({fitness:.2f} < 1.0)")

        # Include explicit external check failures
        for r in reasons:
            if r not in failure_modes:
                failure_modes.append(r)

        # 2. Compare against parent/prior experiments
        trend = "initial"
        if experiment.parent_experiment_id and prior_experiments:
            parent = next(
                (
                    e
                    for e in prior_experiments
                    if e.experiment_id == experiment.parent_experiment_id
                ),
                None,
            )
            if parent and parent.metrics:
                p_sharpe = parent.metrics.get("sharpe", 0.0)
                p_turnover = parent.metrics.get("turnover", 0.0)

                sharpe_diff = sharpe - p_sharpe
                turnover_diff = turnover - p_turnover

                if turnover_diff < -0.10 and sharpe >= p_sharpe - 0.2:
                    observations.append(
                        f"Smoothing reduced turnover from {p_turnover:.2f} "
                        f"to {turnover:.2f} while preserving signal"
                    )
                    trend = "improved"
                elif sharpe_diff > 0.2:
                    observations.append(
                        f"Sharpe improved by +{sharpe_diff:.2f} vs parent"
                    )
                    trend = "improved"
                elif sharpe_diff < -0.3:
                    observations.append(
                        f"Signal deteriorated by {sharpe_diff:.2f} vs parent"
                    )
                    trend = "degraded"
                else:
                    trend = "neutral"

        summary = (
            f"Alpha '{experiment.expression}' ({experiment.experiment_type.value}): "
            f"Sharpe={sharpe:.2f}, Turnover={turnover:.2f}, Fitness={fitness:.2f}. "
            f"Status={'PASSED' if passed else 'REJECTED'}. "
            f"Observations: {'; '.join(observations)}."
        )

        return ExperimentAnalysisResult(
            experiment_id=experiment.experiment_id,
            candidate_id=experiment.candidate.candidate_id,
            hypothesis_id=experiment.hypothesis_id,
            metrics=metrics,
            passed=passed,
            key_observations=observations,
            failure_modes=failure_modes,
            trend_vs_parent=trend,
            analysis_summary=summary,
        )


class FindingSynthesizer:
    """Synthesizes structured research findings across one or more experiments."""

    def synthesize(
        self,
        hypothesis: ResearchHypothesis,
        experiments: list[Experiment],
        *,
        prior_findings: list[ResearchFinding] | None = None,
    ) -> ResearchFinding | None:
        hyp_exps = [
            e for e in experiments if e.hypothesis_id == hypothesis.hypothesis_id
        ]
        if not hyp_exps:
            return None

        supporting: list[str] = []
        contradicting: list[str] = []
        all_failures: list[str] = []

        max_sharpe = 0.0
        best_exp: Experiment | None = None
        has_passed = False

        for exp in hyp_exps:
            metrics = exp.metrics
            sharpe = metrics.get("sharpe", 0.0)
            turnover = metrics.get("turnover", 0.0)
            passed = exp.evaluation.passed if exp.evaluation else False

            if passed or (sharpe >= 1.25 and turnover <= 0.70):
                supporting.append(exp.experiment_id)
                has_passed = True
            elif sharpe < 0.8 or "THRESHOLD_FAILED:sharpe" in exp.rejection_reasons:
                contradicting.append(exp.experiment_id)

            if sharpe > max_sharpe:
                max_sharpe = sharpe
                best_exp = exp

            for reason in exp.rejection_reasons:
                if reason not in all_failures:
                    all_failures.append(reason)

        next_actions: list[str] = []
        tags: list[str] = ["synthesized_finding"]

        if has_passed and best_exp:
            best_sharpe = best_exp.metrics.get("sharpe", 0.0)
            best_turnover = best_exp.metrics.get("turnover", 0.0)
            conclusion = (
                f"Hypothesis validated: Formulation '{best_exp.expression}' "
                f"demonstrates robust signal with Sharpe {best_sharpe:.2f} "
                f"and Turnover {best_turnover:.2f}. "
                "All quality criteria satisfied."
            )
            confidence = min(0.95, 0.70 + 0.08 * len(supporting))
            next_actions = [
                "Promote to submission gate or run final robustness verification."
            ]
            tags.append("validated_hypothesis")
        elif any("HIGH_TURNOVER" in r for r in all_failures):
            if any(
                "ts_decay_linear" in e.expression or "ts_mean" in e.expression
                for e in hyp_exps
            ):
                conclusion = (
                    f"Signal has predictive value (peak Sharpe {max_sharpe:.2f}), "
                    "but persistence remains challenging even with decay smoothing. "
                    "High turnover limits execution feasibility."
                )
                confidence = 0.80
                next_actions = [
                    "Explore longer decay windows (>= 15 days) or low-turnover signals."
                ]
            else:
                conclusion = (
                    f"Raw signal shows initial predictive power "
                    f"(peak Sharpe {max_sharpe:.2f}) but suffers from "
                    "excessive turnover (> 0.70). Time-series decay smoothing required."
                )
                confidence = 0.75
                next_actions = [
                    "Apply ts_decay_linear(expr, 5) or ts_decay_linear(rank(expr), 10)."
                ]
            tags.append("turnover_constrained")
        elif len(hyp_exps) >= 3 and max_sharpe < 0.8:
            conclusion = (
                f"Hypothesis rejected: Formulations tested across {len(hyp_exps)} "
                f"experiments failed to produce meaningful alpha signal "
                f"(maximum Sharpe observed: {max_sharpe:.2f} < 0.80)."
            )
            confidence = 0.88
            next_actions = [
                "Abandon current hypothesis. Pivot to orthogonal data field."
            ]
            tags.append("rejected_hypothesis")
        else:
            conclusion = (
                f"Preliminary findings for hypothesis: {len(hyp_exps)} experiment(s) "
                f"completed with peak Sharpe {max_sharpe:.2f}. "
                "Further exploration of structural variants needed."
            )
            confidence = 0.55 + 0.05 * len(hyp_exps)
            next_actions = ["Continue testing structural variants and normalization."]
            tags.append("preliminary")

        finding_id_hash = hashlib.sha256(
            f"{hypothesis.hypothesis_id}:{len(hyp_exps)}:{conclusion[:40]}".encode()
        ).hexdigest()[:16]

        evidence_summary = (
            f"Evaluated {len(hyp_exps)} experiment(s). "
            f"Supporting: {len(supporting)}, Contradicting: {len(contradicting)}. "
            f"Observed failure modes: {', '.join(all_failures) or 'None'}."
        )

        return ResearchFinding(
            finding_id=f"finding-{finding_id_hash}",
            hypothesis_id=hypothesis.hypothesis_id,
            hypothesis_statement=hypothesis.statement,
            conclusion=conclusion,
            confidence=round(confidence, 2),
            evidence_summary=evidence_summary,
            supporting_experiments=supporting,
            contradicting_experiments=contradicting,
            failure_patterns=all_failures,
            recommended_next_actions=next_actions,
            tags=tags,
            created_at=utc_now(),
        )

def detect_sub_universe_risk(
    sim_result: Any,
    *,
    weight_concentration_threshold: float = 0.20,
    sub_universe_sharpe_threshold: float = -0.40,
) -> SubUniverseRiskSummary:
    """Analyze a simulation or evaluation result for sub-universe risk factors.

    Identifies LOW_SUB_UNIVERSE_SHARPE (< -0.40) and CONCENTRATED_WEIGHT (> 0.20 or check warning).
    """
    reasons: list[str] = []
    low_su_sharpe = False
    conc_weight = False

    metrics: dict[str, float] = {}
    checks: list[Any] = []
    scorecard: dict[str, float] = {}

    if isinstance(sim_result, dict):
        metrics = sim_result.get("metrics", {}) or sim_result
        checks = sim_result.get("checks", []) or sim_result.get("rejection_reasons", [])
        scorecard = sim_result.get("scorecard", {})
        su_sharpe_attr = sim_result.get("sub_universe_sharpe")
        w_conc_attr = sim_result.get("weight_concentration")
    else:
        metrics = getattr(sim_result, "metrics", {}) or getattr(sim_result, "scorecard", {}) or {}
        checks = getattr(sim_result, "checks", []) or getattr(sim_result, "rejection_reasons", [])
        scorecard = getattr(sim_result, "scorecard", {})
        su_sharpe_attr = getattr(sim_result, "sub_universe_sharpe", None)
        w_conc_attr = getattr(sim_result, "weight_concentration", None)

    check_names: list[str] = []
    if isinstance(checks, list):
        for c in checks:
            if isinstance(c, str):
                check_names.append(c)
            elif isinstance(c, dict):
                c_name = c.get("name") or c.get("check", "")
                c_res = c.get("result") or c.get("status", "")
                if c_name:
                    if c_res in ("FAIL", "FAILED"):
                        check_names.append(f"WQ_CHECK_FAILED:{c_name}")
                        check_names.append(c_name)
                    else:
                        check_names.append(c_name)

    su_sharpe: float | None = su_sharpe_attr
    if su_sharpe is None:
        su_sharpe = (
            metrics.get("sub_universe_sharpe")
            or metrics.get("sub_universe.sharpe")
            or scorecard.get("sub_universe_sharpe")
        )

    if su_sharpe is not None and su_sharpe < sub_universe_sharpe_threshold:
        low_su_sharpe = True
        reasons.append("LOW_SUB_UNIVERSE_SHARPE")
    elif any("LOW_SUB_UNIVERSE_SHARPE" in c or ("SUB_UNIVERSE" in c and "SHARPE" in c) for c in check_names):
        low_su_sharpe = True
        reasons.append("LOW_SUB_UNIVERSE_SHARPE")

    w_conc: float | None = w_conc_attr
    if w_conc is None:
        w_conc = (
            metrics.get("weight_concentration")
            or metrics.get("weight_concentration_ratio")
            or scorecard.get("weight_concentration")
        )

    if w_conc is not None and w_conc > weight_concentration_threshold:
        conc_weight = True
        reasons.append("CONCENTRATED_WEIGHT")
    elif any("CONCENTRATED_WEIGHT" in c or ("CONCENTRATED" in c and "WEIGHT" in c) for c in check_names):
        conc_weight = True
        reasons.append("CONCENTRATED_WEIGHT")

    has_risk = low_su_sharpe or conc_weight

    return SubUniverseRiskSummary(
        has_risk=has_risk,
        low_sub_universe_sharpe=low_su_sharpe,
        concentrated_weight=conc_weight,
        sub_universe_sharpe=su_sharpe,
        weight_concentration=w_conc,
        risk_reasons=reasons,
    )
