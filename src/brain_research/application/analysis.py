"""Experiment analysis and structured research finding synthesis.

Transforms raw simulation and evaluation metrics into interpretable quantitative
evidence, failure classifications, and persistent ResearchFinding objects.
"""

from __future__ import annotations

import hashlib
import re
from typing import Any

from pydantic import Field

from brain_research.domain.evaluation import (
    ComponentAttribution,
    DiagnosticReport,
    SubperiodPerformance,
)
from brain_research.domain.models import (
    Experiment,
    ResearchFinding,
    ResearchHypothesis,
    StrictModel,
    SubUniverseRiskSummary,
    utc_now,
)
from brain_research.domain.transformations import (
    classify_component_role,
    decompose_signal_components,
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
    diagnostic_report: DiagnosticReport | None = None


class AlphaDiagnosticEngine:
    """Quantitative feature importance and sub-component ablation diagnosis engine."""

    def estimate_turnover_propensity(self, expr: str) -> float:
        """Estimate relative turnover generation propensity for an expression term."""
        norm = expr.strip()
        score = 1.0

        # Short lookback ts_rank or ts_delta
        rank_match = re.search(r"ts_rank\([^,]+,\s*(\d+)\)", norm)
        if rank_match:
            w = int(rank_match.group(1))
            if w <= 5:
                score += 3.5
            elif w <= 10:
                score += 2.0
        delta_match = re.search(r"(?:ts_delta|delta)\([^,]+,\s*(\d+)\)", norm)
        if delta_match:
            w = int(delta_match.group(1))
            if w <= 5:
                score += 3.5

        # Volatile fields
        if any(f in norm for f in ("volume", "sharesout", "turnover", "trades", "adv")):
            score += 2.2

        # Smoothing reduces turnover
        if "ts_decay_linear" in norm:
            score = max(0.5, score - 3.0)
        if "ts_mean" in norm:
            score = max(0.5, score - 2.0)
        if norm.startswith("group_rank(") and any(f in norm for f in ("close", "open", "vwap", "price")):
            score = 1.5

        return max(0.5, score)

    def analyze_subperiod_stability(
        self,
        yearly_stats: dict[str, Any] | None = None,
        pnl_series: list[float] | None = None,
        metrics: dict[str, float] | None = None,
    ) -> SubperiodPerformance:
        """Analyze sub-period performance breakdown to detect signal decay or lucky spikes."""
        yearly_sharpe: dict[str, float] = {}

        if yearly_stats:
            for y, val in yearly_stats.items():
                if isinstance(val, dict):
                    yearly_sharpe[str(y)] = float(val.get("sharpe", 0.0))
                else:
                    yearly_sharpe[str(y)] = float(val)

        if not yearly_sharpe and metrics:
            for k, v in metrics.items():
                if k.startswith("sharpe_") and len(k) == 11 and k[7:].isdigit():
                    yearly_sharpe[k[7:]] = float(v)
                elif k.startswith("yearly_sharpe_") and k[14:].isdigit():
                    yearly_sharpe[k[14:]] = float(v)

        if not yearly_sharpe and pnl_series and len(pnl_series) >= 252:
            chunk_size = 252
            num_chunks = len(pnl_series) // chunk_size
            for idx in range(num_chunks):
                chunk = pnl_series[idx * chunk_size : (idx + 1) * chunk_size]
                mean_p = sum(chunk) / len(chunk)
                var_p = sum((p - mean_p) ** 2 for p in chunk) / max(1, len(chunk) - 1)
                std_p = var_p ** 0.5
                c_sharpe = (mean_p / std_p) * (252 ** 0.5) if std_p > 1e-9 else 0.0
                yearly_sharpe[f"period_{idx + 1}"] = round(c_sharpe, 2)

        sorted_years = sorted(yearly_sharpe.keys())
        n_years = len(sorted_years)
        if n_years == 0:
            return SubperiodPerformance(
                yearly_sharpe={},
                positive_years_ratio=0.0,
                prior_sharpe=0.0,
                recent_sharpe=0.0,
                decay_rate=0.0,
                stability_flag="STATIONARY_SIGNAL",
                details="No sub-period breakdown available.",
                monthly_pnl=pnl_series or [],
            )

        sharpes = [yearly_sharpe[y] for y in sorted_years]
        pos_years = sum(1 for s in sharpes if s > 0)
        pos_ratio = pos_years / n_years

        # Lucky spike detection
        is_spike = False
        spike_reason = ""
        if pnl_series and len(pnl_series) >= 6:
            pos_pnl = [p for p in pnl_series if p > 0]
            if pos_pnl:
                top2 = sum(sorted(pos_pnl, reverse=True)[:2])
                tot_pos = sum(pos_pnl)
                if tot_pos > 0 and (top2 / tot_pos) >= 0.65:
                    is_spike = True
                    spike_reason = f"Top 2 periods account for {top2 / tot_pos:.1%} of total positive PnL"

        if not is_spike and n_years >= 3:
            pos_sharpes = [s for s in sharpes if s > 0]
            if pos_sharpes:
                tot_pos_s = sum(pos_sharpes)
                max_s = max(pos_sharpes)
                if tot_pos_s > 0 and (max_s / tot_pos_s) >= 0.70 and pos_ratio <= 0.40:
                    is_spike = True
                    spike_reason = (
                        f"Sharpe heavily concentrated in single year ({max_s:.2f}) "
                        f"while {n_years - len(pos_sharpes)} years are non-positive"
                    )

        # Decay detection
        if n_years >= 5:
            recent_years = sorted_years[-3:]
            prior_years = sorted_years[:-3]
        elif n_years >= 4:
            recent_years = sorted_years[-2:]
            prior_years = sorted_years[:-2]
        elif n_years >= 2:
            split_idx = n_years // 2
            prior_years = sorted_years[:split_idx]
            recent_years = sorted_years[split_idx:]
        else:
            prior_years = sorted_years
            recent_years = sorted_years

        prior_sharpe = sum(yearly_sharpe[y] for y in prior_years) / len(prior_years)
        recent_sharpe = sum(yearly_sharpe[y] for y in recent_years) / len(recent_years)
        prior_span = f"{prior_years[0]}-{prior_years[-1]}" if len(prior_years) > 1 else prior_years[0]
        recent_span = f"{recent_years[0]}-{recent_years[-1]}" if len(recent_years) > 1 else recent_years[0]

        decay_rate = max(0.0, (prior_sharpe - recent_sharpe) / prior_sharpe) if prior_sharpe > 0 else 0.0

        if is_spike:
            flag = "LUCKY_SPIKE"
            details = spike_reason
        elif (decay_rate >= 0.35 and prior_sharpe >= 0.80) or (recent_sharpe < 0.80 and prior_sharpe >= 1.25):
            flag = "DECAYING_SIGNAL"
            details = f"Sharpe in {recent_span} dropped to {recent_sharpe:.2f} vs {prior_sharpe:.2f} in {prior_span}"
        else:
            flag = "STATIONARY_SIGNAL"
            details = (
                f"Consistent performance across {n_years} periods "
                f"(positive years ratio: {pos_ratio:.1%}, average Sharpe: {sum(sharpes) / n_years:.2f})"
            )

        return SubperiodPerformance(
            yearly_sharpe=yearly_sharpe,
            positive_years_ratio=round(pos_ratio, 2),
            prior_sharpe=round(prior_sharpe, 2),
            recent_sharpe=round(recent_sharpe, 2),
            decay_rate=round(decay_rate, 2),
            stability_flag=flag,
            details=details,
            monthly_pnl=pnl_series or [],
        )

    def attribute_faults(
        self,
        expression: str,
        metrics: dict[str, float] | None = None,
        failure_modes: list[str] | None = None,
    ) -> tuple[list[ComponentAttribution], str | None, str | None, str, str]:
        """Decompose signal and attribute failure root-cause to sub-components."""
        metrics = metrics or {}
        failure_modes = failure_modes or []
        components = decompose_signal_components(expression)

        attributions: list[ComponentAttribution] = []

        for c in components:
            norm = c.strip()
            is_denom = (
                norm in {"cap", "market_cap", "sharesout"}
                or norm.endswith("/ cap")
                or norm.endswith(", cap)")
                or ("divide(" in expression and expression.endswith(f", {norm})"))
            )
            role = classify_component_role(norm, is_denominator=is_denom)
            attributions.append(
                ComponentAttribution(
                    component_expression=norm,
                    role=role,
                    turnover_contribution=0.0,
                    sharpe_contribution=0.0,
                    is_fault_culprit=False,
                    fault_reason=None,
                    actionable_prescription=None,
                )
            )

        fault_culprit: str | None = None
        fault_reason: str | None = None
        root_cause_attribution = "No component fault detected. Signal operates within risk tolerances."
        actionable_prescription = "Maintain current formulation or explore parameter fine-tuning."

        turnover = metrics.get("turnover", 0.0)
        sharpe = metrics.get("sharpe", 0.0)
        drawdown = metrics.get("drawdown", 0.0)

        # 1. Turnover failure
        if turnover > 0.70 or any("TURNOVER" in m for m in failure_modes):
            propensities = [self.estimate_turnover_propensity(a.component_expression) for a in attributions]
            tot_prop = sum(propensities)
            for a, p in zip(attributions, propensities):
                a.turnover_contribution = round(p / tot_prop, 2) if tot_prop > 0 else round(1.0 / len(attributions), 2)

            max_idx = propensities.index(max(propensities))
            culprit_attr = attributions[max_idx]
            culprit_attr.is_fault_culprit = True
            culprit_attr.fault_reason = "HIGH_TURNOVER_DRIVER"
            fault_culprit = culprit_attr.component_expression
            fault_reason = "HIGH_TURNOVER_DRIVER"

            pct = culprit_attr.turnover_contribution * 100
            root_cause_attribution = (
                f"High turnover is driven by sub-term '{fault_culprit}' "
                f"(Daily turnover contribution ~ {pct:.0f}%)."
            )
            if "volume" in fault_culprit:
                actionable_prescription = (
                    "Replace 'volume' with 'ts_mean(volume, 20)' or apply 'ts_decay_linear(..., 10)'."
                )
            else:
                actionable_prescription = (
                    f"Apply 'ts_decay_linear({fault_culprit}, 10)' or increase lookback window."
                )
            culprit_attr.actionable_prescription = actionable_prescription

        # 2. Toxic Denominator / Drawdown failure
        elif (
            any(a.role == "Noise / Toxic Denominator" for a in attributions)
            or drawdown > 0.25
            or any("DRAWDOWN" in m or "MARGIN" in m for m in failure_modes)
        ):
            denom_attrs = [a for a in attributions if a.role == "Noise / Toxic Denominator"]
            culprit_attr = denom_attrs[0] if denom_attrs else attributions[0]
            culprit_attr.is_fault_culprit = True
            culprit_attr.fault_reason = "UNSTABLE_DENOMINATOR"
            fault_culprit = culprit_attr.component_expression
            fault_reason = "UNSTABLE_DENOMINATOR"

            root_cause_attribution = (
                f"Instability/Drawdown is driven by unconstrained denominator '{fault_culprit}'."
            )
            actionable_prescription = (
                f"Wrap denominator with 'max(abs({fault_culprit}), 0.01)' or apply rank normalization."
            )
            culprit_attr.actionable_prescription = actionable_prescription

        # 3. Low Sharpe failure
        elif sharpe < 0.80 or any("SHARPE" in m for m in failure_modes):
            non_norm = [a for a in attributions if a.role != "Normalizer / Filter"]
            culprit_attr = non_norm[0] if non_norm else attributions[0]
            culprit_attr.is_fault_culprit = True
            culprit_attr.fault_reason = "NOISY_SUBTERM"
            fault_culprit = culprit_attr.component_expression
            fault_reason = "NOISY_SUBTERM"

            root_cause_attribution = (
                f"Weak signal strength is driven by noisy sub-term '{fault_culprit}'."
            )
            actionable_prescription = (
                f"Replace '{fault_culprit}' with orthogonal feature or apply 'group_rank' / 'ts_zscore'."
            )
            culprit_attr.actionable_prescription = actionable_prescription

        return attributions, fault_culprit, fault_reason, root_cause_attribution, actionable_prescription

    def _extract_yearly_stats_and_pnl(
        self,
        experiment: Experiment,
        yearly_stats: dict[str, Any] | None = None,
        pnl_series: list[float] | None = None,
    ) -> tuple[dict[str, Any] | None, list[float] | None]:
        eff_yearly = dict(yearly_stats) if yearly_stats else None
        eff_pnl = list(pnl_series) if pnl_series else None

        cfg = experiment.experiment_config or {}
        if not eff_yearly and "yearly_stats" in cfg:
            eff_yearly = cfg["yearly_stats"]
        if not eff_yearly and "yearly_sharpe" in cfg:
            eff_yearly = cfg["yearly_sharpe"]
        if not eff_pnl and "pnl_series" in cfg:
            eff_pnl = cfg["pnl_series"]
        if not eff_pnl and "monthly_pnl" in cfg:
            eff_pnl = cfg["monthly_pnl"]

        sim = experiment.simulation
        if sim is not None:
            if not eff_pnl:
                sim_pnl = getattr(sim, "pnl", None) or getattr(sim, "pnl_series", None)
                if isinstance(sim_pnl, list):
                    eff_pnl = [float(v) for v in sim_pnl]
            sets = getattr(sim, "metric_sets", {}) or {}
            if not eff_yearly and "yearly" in sets:
                eff_yearly = sets["yearly"]
            if not eff_yearly and "yearly_stats" in sets:
                eff_yearly = sets["yearly_stats"]
            if not eff_yearly and "subperiod" in sets:
                eff_yearly = sets["subperiod"]

        if not eff_yearly:
            m = experiment.metrics or {}
            extracted = {}
            for k, v in m.items():
                if k.startswith("sharpe_") and len(k) == 11 and k[7:].isdigit():
                    extracted[k[7:]] = v
                elif k.startswith("yearly_sharpe_") and k[14:].isdigit():
                    extracted[k[14:]] = v
            if extracted:
                eff_yearly = extracted

        return eff_yearly, eff_pnl

    def diagnose(
        self,
        experiment: Experiment,
        *,
        prior_experiments: list[Experiment] | None = None,
        yearly_stats: dict[str, Any] | None = None,
        pnl_series: list[float] | None = None,
    ) -> DiagnosticReport:
        """Run full quantitative diagnosis on candidate expression, sub-periods and components."""
        eff_yearly, eff_pnl = self._extract_yearly_stats_and_pnl(
            experiment, yearly_stats=yearly_stats, pnl_series=pnl_series
        )

        subperiod_perf = self.analyze_subperiod_stability(
            yearly_stats=eff_yearly,
            pnl_series=eff_pnl,
            metrics=experiment.metrics,
        )

        (
            attributions,
            fault_culprit,
            fault_reason,
            root_cause,
            actionable_rx,
        ) = self.attribute_faults(
            expression=experiment.expression,
            metrics=experiment.metrics,
            failure_modes=experiment.rejection_reasons,
        )

        sub_components = [a.component_expression for a in attributions]

        return DiagnosticReport(
            candidate_id=experiment.candidate.candidate_id,
            expression=experiment.expression,
            sub_components=sub_components,
            component_attributions=attributions,
            subperiod_performance=subperiod_perf,
            fault_culprit=fault_culprit,
            fault_reason=fault_reason,
            root_cause_attribution=root_cause,
            stability_flag=subperiod_perf.stability_flag,
            stability_summary=subperiod_perf.details,
            actionable_prescription=actionable_rx,
        )


class ExperimentAnalyzer:
    """Quantitative analyzer evaluating experiment metrics against domain criteria."""

    def __init__(self, diagnostic_engine: AlphaDiagnosticEngine | None = None) -> None:
        self.diagnostic_engine = diagnostic_engine or AlphaDiagnosticEngine()

    def analyze(
        self,
        experiment: Experiment,
        *,
        prior_experiments: list[Experiment] | None = None,
        hypothesis: ResearchHypothesis | None = None,
        yearly_stats: dict[str, Any] | None = None,
        pnl_series: list[float] | None = None,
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

        # Quantitative feature importance & sub-component ablation diagnosis
        diagnostic_report = self.diagnostic_engine.diagnose(
            experiment,
            prior_experiments=prior_experiments,
            yearly_stats=yearly_stats,
            pnl_series=pnl_series,
        )
        if diagnostic_report.fault_culprit and diagnostic_report.root_cause_attribution:
            observations.append(diagnostic_report.root_cause_attribution)
        if diagnostic_report.stability_flag != "STATIONARY_SIGNAL":
            observations.append(
                f"Cycle stability: {diagnostic_report.stability_flag} ({diagnostic_report.stability_summary})"
            )

        summary = (
            f"Alpha '{experiment.expression}' ({experiment.experiment_type.value}): "
            f"Sharpe={sharpe:.2f}, Turnover={turnover:.2f}, Fitness={fitness:.2f}. "
            f"Status={'PASSED' if passed else 'REJECTED'}. "
            f"Observations: {'; '.join(observations)}."
        )
        if diagnostic_report and diagnostic_report.formatted_report:
            summary = f"{summary}\n\n{diagnostic_report.formatted_report}"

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
            diagnostic_report=diagnostic_report,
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

        # Collect diagnostic report from key experiment
        target_exp = best_exp or hyp_exps[-1]
        diag_engine = AlphaDiagnosticEngine()
        diag_report = diag_engine.diagnose(target_exp)

        finding_id_hash = hashlib.sha256(
            f"{hypothesis.hypothesis_id}:{len(hyp_exps)}:{conclusion[:40]}".encode()
        ).hexdigest()[:16]

        evidence_summary = (
            f"Evaluated {len(hyp_exps)} experiment(s). "
            f"Supporting: {len(supporting)}, Contradicting: {len(contradicting)}. "
            f"Observed failure modes: {', '.join(all_failures) or 'None'}."
        )
        if diag_report and diag_report.formatted_report:
            evidence_summary = f"{evidence_summary}\n\n{diag_report.formatted_report}"
            if not has_passed and diag_report.actionable_prescription:
                if diag_report.actionable_prescription not in next_actions:
                    next_actions.insert(0, diag_report.actionable_prescription)
            if diag_report.stability_flag == "DECAYING_SIGNAL" and "decaying_signal" not in tags:
                tags.append("decaying_signal")
            elif diag_report.stability_flag == "LUCKY_SPIKE" and "lucky_spike" not in tags:
                tags.append("lucky_spike")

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
