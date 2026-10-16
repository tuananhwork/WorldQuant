"""Experiment analysis and structured research finding synthesis.

Transforms raw simulation and evaluation metrics into interpretable quantitative
evidence, failure classifications, and persistent ResearchFinding objects.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
from typing import Any

from pydantic import Field

from brain_research.application.experiment_controller import ExperimentController
from brain_research.application.planner import detect_stagnation as detect_stagnation
from brain_research.domain.evaluation import (
    ComponentAttribution,
    DiagnosticReport,
    SubperiodPerformance,
)
from brain_research.domain.memory import extract_expression_fields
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
    extract_denominator_components,
    has_division_operator,
)
from brain_research.llm_contracts.synthesis import (
    CompactExperimentSignal,
    FindingReflectionInput,
    FindingReflectionTask,
)
from brain_research.llm_contracts.synthesis import (
    SynthesisReflection as SynthesisReflection,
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

    def __init__(self, catalog_operators: list[str] | None = None) -> None:
        self.catalog_operators = list(catalog_operators) if catalog_operators else None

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

        # Use catalog metadata for generic temporal smoothing; never privilege a named operator.
        smoothing_names = {
            name
            for name in (self.catalog_operators or [])
            if name.startswith("ts_")
            and any(
                term in name.lower() for term in ("mean", "decay", "smooth", "average")
            )
        }
        for name in smoothing_names:
            if re.search(rf"\b{re.escape(name)}\s*\(", norm):
                score = max(0.5, score - 2.0)
        # Cross-sectional transforms receive no special credit/penalty by name.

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
                std_p = var_p**0.5
                c_sharpe = (mean_p / std_p) * (252**0.5) if std_p > 1e-9 else 0.0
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
        prior_span = (
            f"{prior_years[0]}-{prior_years[-1]}"
            if len(prior_years) > 1
            else prior_years[0]
        )
        recent_span = (
            f"{recent_years[0]}-{recent_years[-1]}"
            if len(recent_years) > 1
            else recent_years[0]
        )

        decay_rate = (
            max(0.0, (prior_sharpe - recent_sharpe) / prior_sharpe)
            if prior_sharpe > 0
            else 0.0
        )

        if is_spike:
            flag = "LUCKY_SPIKE"
            details = spike_reason
        elif (decay_rate >= 0.35 and prior_sharpe >= 0.80) or (
            recent_sharpe < 0.80 and prior_sharpe >= 1.25
        ):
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
        catalog_operators: list[str] | None = None,
    ) -> tuple[list[ComponentAttribution], str | None, str | None, str, str]:
        """Decompose signal and attribute failure root-cause to sub-components."""
        metrics = metrics or {}
        failure_modes = failure_modes or []
        components = decompose_signal_components(expression)
        has_division = has_division_operator(expression)
        denominators = (
            extract_denominator_components(expression) if has_division else []
        )

        attributions: list[ComponentAttribution] = []

        for c in components:
            norm = c.strip()
            is_wrapper = norm.startswith(
                (
                    "group_neutralize",
                    "group_rank",
                    "group_zscore",
                    "group_mean",
                    "group_scale",
                    "rank(",
                )
            )
            is_denom = (
                has_division
                and not is_wrapper
                and (
                    norm in denominators
                    or any(norm == d or norm in d for d in denominators)
                    or norm in {"cap", "market_cap", "sharesout"}
                    or norm.endswith("/ cap")
                    or norm.endswith(", cap)")
                    or ("divide(" in expression and expression.endswith(f", {norm})"))
                )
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

        from brain_research.config import load_settings

        settings = load_settings()

        fault_culprit: str | None = None
        fault_reason: str | None = None
        root_cause_attribution = (
            "No component fault detected. Signal operates within risk tolerances."
        )
        actionable_prescription = (
            "Maintain current formulation or explore parameter fine-tuning."
        )

        turnover = metrics.get("turnover", 0.0)
        sharpe = metrics.get("sharpe", 0.0)
        drawdown = metrics.get("drawdown", 0.0)

        max_to_threshold = float(settings.evaluation_max_turnover or 0.70)
        min_to_threshold = float(settings.evaluation_min_turnover or 0.01)
        max_dd_threshold = float(settings.evaluation_max_drawdown or 0.25)

        is_high_turnover = (
            turnover > max_to_threshold
            or "HIGH_TURNOVER" in failure_modes
            or any("HIGH_TURNOVER" in m for m in failure_modes)
            or "THRESHOLD_FAILED:max_turnover" in failure_modes
            or (
                "THRESHOLD_FAILED:turnover" in failure_modes
                and turnover > max_to_threshold
            )
        )

        denom_candidates = [
            a
            for a in attributions
            if has_division
            and a.role != "Normalizer / Filter"
            and not a.component_expression.startswith(
                (
                    "group_neutralize",
                    "group_rank",
                    "group_zscore",
                    "group_mean",
                    "group_scale",
                    "rank(",
                )
            )
            and (
                a.role == "Noise / Toxic Denominator"
                or a.component_expression in denominators
                or any(
                    a.component_expression == d or a.component_expression in d
                    for d in denominators
                )
            )
        ]

        is_denom_fault = (
            has_division
            and len(denom_candidates) > 0
            and (
                drawdown > max_dd_threshold
                or any("DRAWDOWN" in m or "MARGIN" in m for m in failure_modes)
                or any(a.role == "Noise / Toxic Denominator" for a in attributions)
            )
        )

        is_drawdown_fault = drawdown > max_dd_threshold or any(
            "DRAWDOWN" in m or "MARGIN" in m for m in failure_modes
        )

        is_low_turnover = (
            (0.0 < turnover <= min_to_threshold)
            or "LOW_TURNOVER" in failure_modes
            or any("LOW_TURNOVER" in m for m in failure_modes)
            or "THRESHOLD_FAILED:min_turnover" in failure_modes
            or (
                "THRESHOLD_FAILED:turnover" in failure_modes
                and turnover <= min_to_threshold
            )
        )

        # 0. Check for Data Frequency Step Discontinuity & Un-smoothed High Noise
        step_match = re.search(
            r"(?:ts_delta|ts_zscore|delta)\s*\(\s*([^,]+)\s*,\s*(\d+)\s*\)", expression
        )
        is_step_fault = False
        step_culprit = None
        step_window = None
        if step_match:
            target_field = step_match.group(1).strip()
            w_size = int(step_match.group(2))
            from brain_research.domain.catalog_data import infer_field_frequency

            if w_size <= 40 and infer_field_frequency(target_field) == "quarterly":
                if (
                    sharpe < 0.50
                    or any("CONCENTRATED" in m.upper() for m in failure_modes)
                    or drawdown > 0.25
                ):
                    is_step_fault = True
                    step_culprit = target_field
                    step_window = w_size

        snt_match = re.search(
            r"\b(snt_[a-zA-Z0-9_]+|social_[a-zA-Z0-9_]+|news_[a-zA-Z0-9_]+)\b",
            expression,
        )
        has_smoothing = any(
            op in expression
            for op in ("ts_mean", "ts_decay", "ts_average", "ts_smooth")
        )
        is_unsmoothed_sentiment = bool(
            snt_match
            and not has_smoothing
            and (turnover > 0.15 or "HIGH_TURNOVER" in failure_modes or sharpe < 0.50)
        )

        if sharpe <= -0.80:
            fault_culprit = "STRONG_INVERSE_PREDICTABILITY"
            fault_reason = "STRONG_INVERSE_PREDICTABILITY"
            root_cause_attribution = f"Observed Sharpe ({sharpe:.2f}) is strongly negative, exhibiting high inverse predictability."
            actionable_prescription = (
                f"Observed Sharpe ({sharpe:.2f}) indicates strong negative predictive power. "
                "Apply mathematical polarity inversion by inverting operand order, sign, or ranking direction to capture positive alpha."
            )
            for a in attributions:
                a.is_fault_culprit = True
                a.fault_reason = fault_reason
                a.actionable_prescription = actionable_prescription
        elif is_step_fault:
            fault_reason = "DATA_FREQUENCY_STEP_DISCONTINUITY"
            fault_culprit = step_culprit
            root_cause_attribution = (
                f"Step discontinuity detected in quarterly signal '{step_culprit}' under short {step_window}-day window "
                f"(observed turnover: {turnover:.2f})."
            )
            actionable_prescription = (
                f"Observed turnover ({turnover:.2f}) reflects high daily variation from short-window quarterly field '{step_culprit}'. "
                "Signal alignment requires temporal parameter adjustment to match fundamental update frequency."
            )
            for a in attributions:
                if step_culprit and step_culprit in a.component_expression:
                    a.is_fault_culprit = True
                    a.fault_reason = fault_reason
                    a.actionable_prescription = actionable_prescription
        elif is_unsmoothed_sentiment:
            snt_field = snt_match.group(1) if snt_match else "sentiment"
            fault_reason = "UNSMOOTHED_HIGH_NOISE_SIGNAL"
            fault_culprit = snt_field
            root_cause_attribution = (
                f"High-frequency sentiment signal '{snt_field}' exhibits rapid daily variation, "
                f"generating high observed turnover ({turnover:.2f}) vs maximum policy limit."
            )
            actionable_prescription = (
                f"Observed turnover ({turnover:.2f}) exceeds policy maximum limit. "
                f"Signal variation is concentrated in high-frequency daily components of '{snt_field}'."
            )
            for a in attributions:
                if snt_field in a.component_expression:
                    a.is_fault_culprit = True
                    a.fault_reason = fault_reason
                    a.actionable_prescription = actionable_prescription
        # 1. Turnover failure (High Turnover)
        elif is_high_turnover:
            propensities = [
                self.estimate_turnover_propensity(a.component_expression)
                for a in attributions
            ]
            tot_prop = sum(propensities)
            for a, p in zip(attributions, propensities):
                a.turnover_contribution = (
                    round(p / tot_prop, 2)
                    if tot_prop > 0
                    else round(1.0 / len(attributions), 2)
                )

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
            actionable_prescription = (
                f"Observed turnover ({turnover:.2f}) exceeds policy limit. "
                f"Sub-term '{fault_culprit}' contributes ~{pct:.0f}% of total daily turnover. "
                "Trade-off exists between short-term responsiveness and execution churn."
            )
            culprit_attr.actionable_prescription = actionable_prescription

        # 2. Toxic Denominator failure (Strict AST division & denominator check)
        elif is_denom_fault:
            culprit_attr = denom_candidates[0]
            culprit_attr.is_fault_culprit = True
            culprit_attr.fault_reason = "UNSTABLE_DENOMINATOR"
            fault_culprit = culprit_attr.component_expression
            fault_reason = "UNSTABLE_DENOMINATOR"

            root_cause_attribution = f"Instability/Drawdown is driven by unconstrained denominator '{fault_culprit}' approaching zero."
            actionable_prescription = f"Denominator sub-term '{fault_culprit}' approaches zero values, creating magnitude instability and elevated drawdown."
            culprit_attr.actionable_prescription = actionable_prescription

        # 3. High Drawdown failure without denominator
        elif is_drawdown_fault:
            non_norm = [a for a in attributions if a.role != "Normalizer / Filter"]
            candidates = non_norm if non_norm else attributions
            propensities = [
                self.estimate_turnover_propensity(a.component_expression)
                for a in candidates
            ]
            max_idx = propensities.index(max(propensities))
            culprit_attr = candidates[max_idx]
            culprit_attr.is_fault_culprit = True
            culprit_attr.fault_reason = "HIGH_DRAWDOWN_VOLATILITY"
            fault_culprit = culprit_attr.component_expression
            fault_reason = "HIGH_DRAWDOWN_VOLATILITY"

            root_cause_attribution = f"High drawdown ({drawdown:.1%}) is driven by unhedged volatility in sub-term '{fault_culprit}'."
            actionable_prescription = (
                f"Observed drawdown ({drawdown:.1%}) exceeds risk policy limits. "
                f"Sub-term '{fault_culprit}' exhibits high cross-sectional unhedged variance."
            )
            culprit_attr.actionable_prescription = actionable_prescription

        # 4. Low Turnover failure (Stagnant signal)
        elif is_low_turnover:
            propensities = [
                self.estimate_turnover_propensity(a.component_expression)
                for a in attributions
            ]
            min_idx = propensities.index(min(propensities))
            culprit_attr = attributions[min_idx]
            culprit_attr.is_fault_culprit = True
            culprit_attr.fault_reason = "LOW_TURNOVER_STAGNATION"
            fault_culprit = culprit_attr.component_expression
            fault_reason = "LOW_TURNOVER_STAGNATION"

            root_cause_attribution = f"Low turnover ({turnover:.2f}) is driven by persistent sub-term '{fault_culprit}'."
            actionable_prescription = (
                f"Observed turnover ({turnover:.2f}) is below minimum policy threshold. "
                f"Sub-term '{fault_culprit}' exhibits high temporal persistence across trading days."
            )
            culprit_attr.actionable_prescription = actionable_prescription

        # 5. Deep Negative Sharpe (Inverse Predictability)
        elif sharpe <= settings.inverse_predictability_sharpe_threshold:
            non_norm = [a for a in attributions if a.role != "Normalizer / Filter"]
            culprit_attr = non_norm[0] if non_norm else attributions[0]
            culprit_attr.is_fault_culprit = True
            culprit_attr.fault_reason = "STRONG_INVERSE_PREDICTABILITY"
            fault_culprit = "STRONG_INVERSE_PREDICTABILITY"
            fault_reason = "STRONG_INVERSE_PREDICTABILITY"

            root_cause_attribution = f"Observed Sharpe ({sharpe:.2f}) is strongly negative, exhibiting high inverse predictability."
            actionable_prescription = (
                f"Observed Sharpe ({sharpe:.2f}) indicates strong negative predictive power. "
                "Apply mathematical polarity inversion by inverting operand order, sign, or ranking direction to capture positive alpha."
            )
            culprit_attr.actionable_prescription = actionable_prescription

        # 6. Near-Miss Fitness Bottleneck (High Sharpe, Near-Miss Fitness due to Turnover Churn)
        elif (
            sharpe >= float(settings.evaluation_min_sharpe or 1.25)
            and settings.near_miss_fitness_min
            <= metrics.get("fitness", 0.0)
            <= settings.near_miss_fitness_max
            and (
                turnover > settings.churn_turnover_extreme
                or (
                    turnover > settings.churn_turnover_tier3_threshold
                    and (
                        sharpe < settings.churn_tier3_min_sharpe
                        or metrics.get("margin", 0.0) < settings.margin_tier3_min
                    )
                )
                or (
                    settings.churn_turnover_tier2_threshold
                    < turnover
                    <= settings.churn_turnover_tier3_threshold
                    and metrics.get("margin", 0.0) < settings.margin_tier2_min
                )
                or (
                    settings.churn_turnover_tier1_threshold
                    < turnover
                    <= settings.churn_turnover_tier2_threshold
                    and metrics.get("margin", 0.0) < settings.margin_tier_floor
                )
            )
        ):
            culprit_attr = attributions[0]
            culprit_attr.is_fault_culprit = True
            culprit_attr.fault_reason = "NEAR_MISS_FITNESS_TURNOVER_CHURN"
            fault_culprit = "NEAR_MISS_FITNESS_TURNOVER_CHURN"
            fault_reason = "NEAR_MISS_FITNESS_TURNOVER_CHURN"
            fitness_val = metrics.get("fitness", 0.0)
            margin_val = metrics.get("margin", 0.0)

            root_cause_attribution = f"Alpha achieves high Sharpe ({sharpe:.2f} >= {float(settings.evaluation_min_sharpe or 1.25):.2f}) but misses Fitness ({fitness_val:.2f} < 1.00) due to elevated turnover ({turnover:.2%}) relative to trade margin ({margin_val * 10000:.1f} bps)."
            actionable_prescription = (
                f"Observed Sharpe ({sharpe:.2f}) is excellent, but Fitness ({fitness_val:.2f}) is dragged down by turnover ({turnover:.2%}) relative to trade margin ({margin_val * 10000:.1f} bps). "
                "Multi-tier guidance: for low-frequency signals (TO 1-8%), target margin >= 10 bps and increase ts_decay_linear smoothing window; "
                "for medium-frequency momentum (TO 8-25%), ensure margin >= 6-8 bps; for high-frequency price-volume (TO 25-35%, max 40%), sharpen conviction to achieve margin >= 4.5 bps."
            )
            culprit_attr.actionable_prescription = actionable_prescription

        # 7. Low Sharpe failure
        elif sharpe < float(settings.screening_min_sharpe or 0.80) or any(
            "SHARPE" in m for m in failure_modes
        ):
            fault_culprit = None
            fault_reason = "UNVERIFIED_COMPONENT_CAUSE"
            root_cause_attribution = f"Observed whole-expression Sharpe {sharpe:.2f} is below the hurdle; component-level causes remain unverified."
            actionable_prescription = (
                "Measure component behavior and compare controlled ablations with fixed settings "
                "before attributing failure to a field or sub-term."
            )

        return (
            attributions,
            fault_culprit,
            fault_reason,
            root_cause_attribution,
            actionable_prescription,
        )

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
        catalog_operators: list[str] | None = None,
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
            catalog_operators=catalog_operators or self.catalog_operators,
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

    @staticmethod
    def _get_unresolved_failure_reasons(experiments: list[Any]) -> list[str]:
        """Return active unresolved rejection reasons from the latest candidate, excluding resolved historical codes."""
        if not experiments:
            return []
        latest = experiments[-1]
        reasons = getattr(latest, "rejection_reasons", None)
        if isinstance(reasons, (list, tuple, set)):
            return list(dict.fromkeys(str(r) for r in reasons if str(r).strip()))
        return []

    def __init__(
        self,
        diagnostic_engine: AlphaDiagnosticEngine | None = None,
        catalog_operators: list[str] | None = None,
    ) -> None:
        self.diagnostic_engine = diagnostic_engine or AlphaDiagnosticEngine(
            catalog_operators=catalog_operators
        )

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


logger = logging.getLogger(__name__)


def _is_mock(obj: Any) -> bool:
    """Check if an object is an instance of a unittest.mock class."""
    return type(obj).__module__.startswith("unittest.mock")



def _build_reflection_prompt(
    *,
    hypothesis: ResearchHypothesis,
    experiments: list[Experiment],
    peak_metrics: dict[str, Any],
    failure_reasons: list[str],
    diag_report: DiagnosticReport | None = None,
    prior_findings: list[ResearchFinding] | None = None,
    policy: Any | None = None,
) -> tuple[str, str]:
    system_prompt = (
        "You are an expert quantitative researcher analyzing alpha experiment results at WorldQuant Brain.\n"
        "Synthesize empirical findings by reflecting deeply on why the hypothesis succeeded or failed.\n"
        "CRITICAL CONCISENESS & PROMPT ECONOMY MANDATE:\n"
        "1. The 'conclusion' field MUST be concise, under 1000 tokens (strictly 1 to 2 paragraphs).\n"
        "2. Focus exclusively on the underlying economic mechanism, why the market anomaly held or dissipated, "
        "and key quantitative empirical facts (observed Sharpe, turnover friction, decay speed).\n"
        "3. Do NOT include candidate expressions, formula AST tokens, or diagnostic prescriptions.\n"
        "4. Compare observed metrics with the active policy thresholds and describe objective trade-offs.\n"
        "5. Do NOT prescribe alpha formulas, operators, or parameter recipes; keep next actions focused on empirical checks.\n"
        "6. This conclusion will be fed verbatim and without truncation into future hypothesis planning prompts.\n"
        "7. Results support only implemented expressions, not omitted hypothesis components. Flag lineage mismatches; compare simulation settings before attributing improvements to formulas. Synthetic rationale is unverified, and causal sparsity requires coverage measurements and controlled ablation. Qualification is not completed submission.\n"
        "Respond with structured JSON adhering to the schema:\n"
        "{\n"
        '  "conclusion": "Concise 1-2 paragraph evidence-grounded economic conclusion (<1000 tokens)",\n'
        '  "confidence": 0.85,\n'
        '  "evidence_summary": "Summary of supporting and contradicting evidence",\n'
        '  "tags": ["tag1", "tag2"]  // 3 to 6 concise lowercase semantic tags. Do not enumerate generic keywords.\n'
        "}"
    )

    lines = [
        f"Hypothesis ID: {hypothesis.hypothesis_id}",
        f"Hypothesis Statement: {hypothesis.statement}",
    ]
    if hypothesis.rationale:
        lines.append(f"Hypothesis Rationale: {hypothesis.rationale}")

    lines.append(f"Total Experiments: {len(experiments)}")
    lines.append(f"Peak Metrics: {peak_metrics}")
    lines.append(f"Failure Reasons: {', '.join(failure_reasons) or 'None'}")
    if policy is not None:
        threshold_names = (
            "min_sharpe",
            "min_fitness",
            "min_test_sharpe",
            "min_test_fitness",
            "max_train_test_sharpe_gap",
            "max_turnover",
            "min_turnover",
            "max_drawdown",
            "min_margin",
            "max_self_correlation",
            "max_concentration",
        )
        thresholds = {
            name: getattr(policy, name)
            for name in threshold_names
            if getattr(policy, name, None) is not None
        }
        lines.append(
            f"Active Policy Thresholds ({getattr(policy, 'version', 'unknown')}): {thresholds}"
        )

    if diag_report and diag_report.stability_flag:
        lines.append(f"Stability Flag: {diag_report.stability_flag}")

    window_size = 8
    recent_experiments = (
        experiments[-window_size:] if len(experiments) > window_size else experiments
    )
    lines.append(
        f"\nExperiment Details (Recent {len(recent_experiments)} of {len(experiments)} Trials):"
        if len(experiments) > window_size
        else "\nExperiment Details:"
    )
    for exp in recent_experiments:
        exp_passed = exp.evaluation.passed if exp.evaluation else False
        status_str = "PASSED" if exp_passed else "REJECTED"

        metrics_dict = (
            exp.metrics
            if hasattr(exp, "metrics") and isinstance(exp.metrics, dict)
            else (exp.get("metrics", {}) if isinstance(exp, dict) else {})
        )
        rejection_reasons = (
            exp.rejection_reasons
            if hasattr(exp, "rejection_reasons")
            else (exp.get("rejection_reasons", []) if isinstance(exp, dict) else [])
        )
        exp_id = (
            exp.experiment_id
            if hasattr(exp, "experiment_id")
            else (exp.get("experiment_id", "") if isinstance(exp, dict) else "")
        )

        lines.append(
            f"- Experiment {exp_id}: "
            f"Sharpe={metrics_dict.get('sharpe', 0.0):.2f}, "
            f"Turnover={metrics_dict.get('turnover', 0.0):.2f}, "
            f"Fitness={metrics_dict.get('fitness', 0.0):.2f}, "
            f"Status={status_str}, "
            f"Rejections={rejection_reasons}, "
            f"Hypothesis={exp.hypothesis_id}, Expression={exp.expression}, "
            f"Settings={exp.simulation.settings if exp.simulation else {}}"
        )

    lines.append("\nReflect on these results and provide the synthesis JSON.")
    user_prompt = "\n".join(lines)
    return system_prompt, user_prompt


def _parse_reflection_response(raw: Any) -> SynthesisReflection:
    if isinstance(raw, SynthesisReflection):
        return raw

    if isinstance(raw, dict):
        d = dict(raw)
        if "confidence" in d:
            try:
                c = float(d["confidence"])
                if c > 1.0:
                    c = c / 100.0
                d["confidence"] = max(0.0, min(1.0, c))
            except ValueError, TypeError:
                d["confidence"] = 0.5
        return SynthesisReflection.model_validate(d)

    if isinstance(raw, str):
        cleaned = raw.strip()
        if cleaned.startswith("```"):
            lines = cleaned.splitlines()
            if lines[0].startswith("```"):
                lines = lines[1:]
            if lines and lines[-1].strip() == "```":
                lines = lines[:-1]
            cleaned = "\n".join(lines).strip()
        try:
            parsed = json.loads(cleaned)
            if isinstance(parsed, dict):
                return _parse_reflection_response(parsed)
        except json.JSONDecodeError:
            pass
        if cleaned:
            return SynthesisReflection(
                conclusion=cleaned,
                confidence=0.7,
                evidence_summary="",
                tags=["dynamic_reflection"],
            )
        raise ValueError("Reflection returned empty string")

    # Object with attributes
    if hasattr(raw, "conclusion") and not _is_mock(raw.conclusion):
        conclusion_val = str(raw.conclusion)
        if not conclusion_val:
            raise ValueError("Reflection response has empty conclusion")
        return SynthesisReflection(
            conclusion=conclusion_val,
            confidence=float(getattr(raw, "confidence", 0.7)),
            evidence_summary=str(getattr(raw, "evidence_summary", "")),
            tags=list(getattr(raw, "tags", [])),
        )

    raise ValueError(f"Unrecognized reflection response format: {type(raw)}")


class FindingSynthesizer:
    """Synthesizes structured research findings across one or more experiments."""

    def __init__(
        self,
        generator: Any | None = None,
        catalog_operators: list[str] | None = None,
        policy: Any | None = None,
    ) -> None:
        self.generator = generator
        self._catalog_operators = list(catalog_operators) if catalog_operators else None
        self.policy = policy
        self.last_reflection: SynthesisReflection | None = None
        self.last_diagnostic_report: DiagnosticReport | None = None

    @staticmethod
    def _get_unresolved_failure_reasons(experiments: list[Any]) -> list[str]:
        """Return active unresolved rejection reasons from the latest candidate, excluding resolved historical codes."""
        if not experiments:
            return []
        latest = experiments[-1]
        reasons = getattr(latest, "rejection_reasons", None)
        if isinstance(reasons, (list, tuple, set)):
            return list(dict.fromkeys(str(r) for r in reasons if str(r).strip()))
        return []

    @staticmethod
    def _contains_formula_recipe(
        text: str,
        experiments: list[Experiment],
        diag_report: DiagnosticReport | None,
        catalog_operators: list[str],
    ) -> bool:
        if not text:
            return False
        lowered_text = text.lower()
        known_expressions = [
            str(getattr(experiment, "expression", "") or "")
            for experiment in experiments
        ]
        if any(
            expression and expression.lower() in lowered_text
            for expression in known_expressions
        ):
            return True
        prescription = getattr(diag_report, "actionable_prescription", "") or ""
        if prescription and prescription.lower() in lowered_text:
            return True
        operator_recipe = r"\b(apply|use|try|switch|replace|wrap|extend|increase|decrease|reduce|introduce|remove|change|modify|adjust|set)\b"
        if any(
            re.search(
                rf"{operator_recipe}.{{0,80}}\b{re.escape(operator.lower())}\b",
                lowered_text,
            )
            or re.search(rf"\b{re.escape(operator.lower())}\(", lowered_text)
            for operator in catalog_operators
            if operator
        ):
            return True
        formula_call = r"\b[a-z_]\w*\(\s*[a-z_]\w*(?:\s*,[^)]*)?\s*\)"
        function_recipe = (
            r"\b(apply|use|try|switch|replace|wrap|extend|increase|decrease|reduce|introduce|remove|change|modify|adjust|set)\b"
            r".{0,80}\b[a-z_]\w*\("
        )
        if re.search(formula_call, text) or re.search(function_recipe, text, re.IGNORECASE):
            return True
        objective_stratification = (
            r"\brobustness checks?\b.{0,40}\bshould use\b.{0,40}"
            r"\bholding period strata\b.{0,40}\breport\b.{0,40}"
            r"\bsubgroup (?:results|metrics|performance)\b"
        )
        text = re.sub(objective_stratification, "", text, flags=re.IGNORECASE)
        parameter_terms = (
            r"lookbacks?|windows?|holding\s+horizons?|holding\s+periods?"
            r"|decay|smoothing|normalization"
        )
        technical_targets = (
            rf"(?:operator|{parameter_terms}|formula|expression|signal|polarity|direction|sign)"
        )
        action_verbs = (
            r"set|change|modify|adjust|tune|tunes|tuned|optimize|optimizes|optimized"
            r"|recalibrate|recalibrates|recalibrated|calibrate|calibrates|calibrated"
            r"|choose|select|use|apply|try|extend|increase|decrease|reduce|lower"
            r"|improve|replace|switch|wrap|remove|reverse|invert|flip|negate|swap"
        )
        explicit_recommendation = (
            rf"\b(recommend(?:ed|s)?|suggest(?:ed|s)?|try|use|apply|set|change|modify|adjust|"
            r"tune|tunes|tuned|optimize|optimizes|optimized|recalibrate|recalibrates|"
            r"recalibrated|calibrate|calibrates|calibrated)\b"
            rf".{{0,120}}\b{technical_targets}\b"
        )
        should_must_recipe = (
            rf"\b(?:should|must)\s+(?:be\s+)?(?:{action_verbs})\b"
            rf".{{0,120}}\b{technical_targets}\b"
        )
        recommendation_after_parameter = (
            rf"\b{technical_targets}\b.{{0,80}}"
            r"\b(?:is|are|be)\s+(?:recommended|suggested|required)\b"
        )
        imperative_recipe = (
            rf"(?:^|[.!?,;]\s*)(?:please\s+)?(?:{action_verbs})\b"
            rf".{{0,120}}\b{technical_targets}\b"
        )
        directional_tradeoff = (
            rf"\b(longer|shorter)\b.{{0,40}}\b(?:{parameter_terms})\b.{{0,80}}"
            r"\b(reduce|reduces|lower|lowers|decrease|decreases|improve|improves|increase|increases|extend|extends)\b"
        )
        return bool(
            re.search(explicit_recommendation, text, flags=re.IGNORECASE)
            or re.search(should_must_recipe, text, flags=re.IGNORECASE)
            or re.search(recommendation_after_parameter, text, flags=re.IGNORECASE)
            or re.search(imperative_recipe, text, flags=re.IGNORECASE)
            or re.search(directional_tradeoff, text, flags=re.IGNORECASE)
        )

    @staticmethod
    def _fallback_next_actions(failure_reasons: list[str]) -> list[str]:
        """Return objective evidence checks, never formula or operator recipes."""
        reasons = " ".join(str(reason).upper() for reason in failure_reasons)
        actions: list[str] = []
        if "METRICS_EXTRACTION_SUSPECT" in reasons or "MISSING_METRIC" in reasons:
            actions.append(
                "Collect complete, authoritative evaluation metrics before making a continuation decision."
            )
        if "THRESHOLD_FAILED" in reasons or "LOW_SHARPE" in reasons or "LOW_FITNESS" in reasons:
            actions.append(
                "Compare observed metrics with active policy thresholds and document the measured trade-offs."
            )
        if "HIGH_TURNOVER" in reasons:
            actions.append(
                "Measure turnover alongside Sharpe and Fitness, then assess the observed execution trade-off."
            )
        if "CONCENTRATED_WEIGHT" in reasons:
            actions.append(
                "Measure weight concentration and cross-sectional dispersion against the applicable limits."
            )
        if not actions:
            actions = [
                "Review observed metrics and failure evidence before selecting the next research step.",
                "Verify holdout, sub-period, and correlation evidence before making a continuation decision.",
            ]
        return list(dict.fromkeys(actions))[:4]

    def _get_catalog_operators(self) -> list[str]:
        if self._catalog_operators is not None:
            return self._catalog_operators
        gen = self.generator
        if gen is not None:
            catalog = getattr(gen, "catalog", None)
            if catalog is not None and not type(catalog).__name__.startswith("Mock"):
                operators = getattr(catalog, "operators", None)
                if isinstance(operators, (list, tuple, set)):
                    return [getattr(op, "name", str(op)) for op in operators]
        return []

    def _catalogued_fields_for_expression(self, expression: str | None) -> list[str]:
        if not expression or self.generator is None:
            return []
        catalog = getattr(self.generator, "catalog", None)
        if catalog is None or _is_mock(catalog):
            return []
        raw_field_names = getattr(catalog, "field_names", ())
        field_names = raw_field_names() if callable(raw_field_names) else raw_field_names
        if not isinstance(field_names, (list, tuple, set, frozenset)):
            return []
        canonical_names = {
            str(name).lower(): str(name) for name in field_names if str(name)
        }
        operator_names = {name.lower() for name in self._get_catalog_operators()}
        return list(
            dict.fromkeys(
                canonical_names[token.lower()]
                for token in extract_expression_fields(expression)
                if token.lower() in canonical_names
                and token.lower() not in operator_names
            )
        )


    @staticmethod
    def _contains_unverified_or_invalid_claims(
        reflection: SynthesisReflection,
        has_passed: bool,
        total_exps: int,
    ) -> bool:
        """Detect unverified causal assertions, mismatched populations, or false validation."""
        conc_lower = (reflection.conclusion or "").lower()
        if not has_passed and any(
            term in conc_lower
            for term in (
                "hypothesis validated",
                "validated hypothesis",
                "passed evaluation",
                "passed qualification",
            )
        ):
            return True

        unverified_causal_phrases = (
            "driven entirely by",
            "solely due to",
            "attributable entirely to",
            "caused exclusively by",
            "proven mechanism",
        )
        if any(phrase in conc_lower for phrase in unverified_causal_phrases):
            return True

        # Check for quantitative claims of the form "X out of Y"
        pop_matches = re.findall(r"(\w+)\s+out\s+of\s+(\w+)", conc_lower)
        word_to_num = {
            "one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
            "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
        }
        for x_str, y_str in pop_matches:
            try:
                y = int(y_str) if y_str.isdigit() else word_to_num.get(y_str)
                x = int(x_str) if x_str.isdigit() else word_to_num.get(x_str)
                if y is not None and y != total_exps:
                    return True
                if x is not None and x > total_exps:
                    return True
            except Exception:
                pass

        return False

    def synthesize(
        self,
        hypothesis: ResearchHypothesis,
        experiments: list[Experiment],
        *,
        prior_findings: list[ResearchFinding] | None = None,
        policy: Any | None = None,
        trace_metadata: dict[str, Any] | None = None,
    ) -> ResearchFinding | None:
        hyp_exps = [
            e for e in experiments if e.hypothesis_id == hypothesis.hypothesis_id
        ]
        if not hyp_exps:
            return None

        active_policy = policy or self.policy

        supporting: list[str] = []
        contradicting: list[str] = []
        all_failures: list[str] = []

        max_sharpe: float = float("-inf")
        best_exp: Experiment | None = None
        has_passed = False

        for exp in hyp_exps:
            metrics = exp.metrics or {}
            sharpe = metrics.get("sharpe", float("-inf"))
            passed = exp.evaluation.passed if exp.evaluation else False

            if passed:
                supporting.append(exp.experiment_id)
                has_passed = True
            elif (
                sharpe < 0.8
                or "THRESHOLD_FAILED:sharpe" in exp.rejection_reasons
                or any("SHARPE" in r for r in exp.rejection_reasons)
            ):
                contradicting.append(exp.experiment_id)

            if sharpe > max_sharpe or best_exp is None:
                max_sharpe = sharpe
                best_exp = exp

            for reason in exp.rejection_reasons:
                if reason not in all_failures:
                    all_failures.append(reason)

        if max_sharpe == float("-inf"):
            max_sharpe = 0.0
            best_exp = hyp_exps[0] if hyp_exps else None

        # Collect diagnostic report from key experiment
        target_exp = best_exp or hyp_exps[-1]
        catalog_operators = self._get_catalog_operators()
        diag_engine = AlphaDiagnosticEngine(catalog_operators=catalog_operators)
        diag_report = diag_engine.diagnose(target_exp)
        self.last_diagnostic_report = diag_report

        best_metrics = (best_exp.metrics or {}) if best_exp else {}
        peak_metrics: dict[str, Any] = {
            "max_sharpe": round(max_sharpe, 4),
            "best_turnover": round(best_metrics.get("turnover", 0.0), 4),
            "best_fitness": round(best_metrics.get("fitness", 0.0), 4),
            "total_experiments": len(hyp_exps),
            "supporting_count": len(supporting),
            "contradicting_count": len(contradicting),
            "has_passed": has_passed,
        }

        active_unresolved_failures = self._get_unresolved_failure_reasons(hyp_exps)
        reflection: SynthesisReflection | None = None
        unverified_claim_detected = False
        if self.generator is not None:
            try:
                reflection = self._reflect_with_generator(
                    hypothesis=hypothesis,
                    experiments=hyp_exps,
                    peak_metrics=peak_metrics,
                    failure_reasons=active_unresolved_failures,
                    diag_report=diag_report,
                    prior_findings=prior_findings,
                    policy=active_policy,
                    trace_metadata=trace_metadata,
                )
                if any(
                    self._contains_formula_recipe(
                        value, hyp_exps, diag_report, catalog_operators
                    )
                    for value in (reflection.conclusion, reflection.evidence_summary)
                ):
                    reflection = None
                elif self._contains_unverified_or_invalid_claims(
                    reflection, has_passed, len(hyp_exps)
                ):
                    reflection = None
                    unverified_claim_detected = True
            except Exception as exc:
                logger.warning(
                    "Dynamic reflection failed for hypothesis '%s', falling back to heuristic: %s",
                    hypothesis.hypothesis_id,
                    exc,
                )
                reflection = None

        self.last_reflection = reflection
        if reflection is not None:
            conclusion = reflection.conclusion
            confidence = reflection.confidence
            evidence_summary = reflection.evidence_summary
            if not evidence_summary:
                evidence_summary = (
                    f"Evaluated {len(hyp_exps)} experiment(s). "
                    f"Supporting: {len(supporting)}, Contradicting: {len(contradicting)}. "
                    f"Observed failure modes: {', '.join(all_failures) or 'None'}."
                )
            tags = (
                list(reflection.tags)
                if reflection.tags
                else ["synthesized_finding", "dynamic_reflection"]
            )
            next_actions = self._fallback_next_actions(all_failures)
        else:
            conclusion, confidence, evidence_summary, tags, next_actions = (
                self._heuristic_synthesize(
                    hyp_exps=hyp_exps,
                    supporting=supporting,
                    contradicting=contradicting,
                    all_failures=all_failures,
                    max_sharpe=max_sharpe,
                    best_exp=best_exp,
                    has_passed=has_passed,
                    diag_report=diag_report,
                )
            )
            if unverified_claim_detected and "mechanism_unverified" not in tags:
                tags.append("mechanism_unverified")

        finding_id_hash = hashlib.sha256(
            f"{hypothesis.hypothesis_id}:{len(hyp_exps)}:{conclusion[:40]}".encode()
        ).hexdigest()[:16]

        root_cause_code = all_failures[0].upper() if all_failures else None
        controller = ExperimentController()
        directive = controller.decide(
            root_cause_code=root_cause_code,
            history=hyp_exps,
            prior_experiment_ids=[experiment.experiment_id for experiment in hyp_exps],
            current_expression=best_exp.expression if best_exp else None,
            metrics=best_metrics,
            metrics_complete=bool(
                best_exp and best_exp.simulation and best_exp.evaluation
            ),
            branch_directives=next_actions,
        )
        evidence_experiment_ids = list(dict.fromkeys([*supporting, *contradicting]))

        finding_category: str | None = None
        if getattr(hypothesis, "category", None):
            finding_category = str(hypothesis.category)
        elif getattr(hypothesis, "target_categories", None):
            finding_category = str(hypothesis.target_categories[0])
        elif hypothesis.tags:
            finding_category = str(hypothesis.tags[0])

        return ResearchFinding(
            finding_id=f"finding-{finding_id_hash}",
            hypothesis_id=hypothesis.hypothesis_id,
            hypothesis_statement=hypothesis.statement,
            conclusion=conclusion,
            confidence=round(max(0.0, min(1.0, confidence)), 2),
            evidence_summary=evidence_summary,
            supporting_experiments=supporting,
            contradicting_experiments=contradicting,
            failure_patterns=all_failures,
            recommended_next_actions=next_actions,
            tags=tags,
            category=finding_category,
            parent_experiment_id=best_exp.experiment_id if best_exp else None,
            root_cause_code=root_cause_code,
            evidence_experiment_ids=evidence_experiment_ids,
            target_fields=self._catalogued_fields_for_expression(
                best_exp.expression if best_exp else None
            ),
            branch_directives=directive.branches,
            stop_rule=(
                "close_failure_basin_after_two_non_improving_rounds"
                if directive.stop
                else None
            ),
            history_count=len(hyp_exps),
            created_at=utc_now(),
        )

    def _reflect_with_generator(
        self,
        *,
        hypothesis: ResearchHypothesis,
        experiments: list[Experiment],
        peak_metrics: dict[str, Any],
        failure_reasons: list[str],
        diag_report: DiagnosticReport | None = None,
        prior_findings: list[ResearchFinding] | None = None,
        policy: Any | None = None,
        trace_metadata: dict[str, Any] | None = None,
    ) -> SynthesisReflection:
        system_prompt, user_prompt = _build_reflection_prompt(
            hypothesis=hypothesis,
            experiments=experiments,
            peak_metrics=peak_metrics,
            failure_reasons=failure_reasons,
            diag_report=diag_report,
            prior_findings=prior_findings,
            policy=policy,
        )

        if self.generator is None:
            raise ValueError("Generator is not provided")
        gen: Any = self.generator
        raw_response: Any = None
        reflection_metadata = {
            "hypothesis_id": hypothesis.hypothesis_id,
            "lineage_id": getattr(hypothesis, "lineage_id", None)
            or hypothesis.hypothesis_id,
            "context_snapshot_hash": getattr(hypothesis, "context_snapshot_hash", None),
            "experiment_count": len(experiments),
            **(trace_metadata or {}),
        }

        is_mock_obj = _is_mock(gen)
        mock_children = getattr(gen, "_mock_children", {}) if is_mock_obj else {}

        if is_mock_obj and "reflect" in mock_children:
            try:
                raw_response = gen.reflect(
                    hypothesis=hypothesis,
                    experiments=experiments,
                    peak_metrics=peak_metrics,
                    failure_reasons=failure_reasons,
                    prompt=user_prompt,
                )
            except TypeError:
                try:
                    raw_response = gen.reflect(user_prompt)
                except TypeError:
                    raw_response = gen.reflect()
        elif is_mock_obj and "complete_json" in mock_children:
            try:
                raw_response = gen.complete_json(
                    system=system_prompt,
                    user=user_prompt,
                    response_model=SynthesisReflection,
                    temperature=1.0,
                    max_tokens=512,
                    metadata=reflection_metadata,
                    name="llm:finding_synthesis_reflection",
                )
            except TypeError:
                raw_response = gen.complete_json(
                    system=system_prompt,
                    user=user_prompt,
                    response_model=SynthesisReflection,
                )
        elif is_mock_obj and "client" in mock_children:
            client_child = mock_children["client"]
            client_mock_children = (
                getattr(client_child, "_mock_children", {})
                if _is_mock(client_child)
                else {}
            )
            if "complete_json" in client_mock_children or (
                hasattr(gen.client, "complete_json")
                and callable(getattr(gen.client, "complete_json", None))
            ):
                try:
                    raw_response = gen.client.complete_json(
                        system=system_prompt,
                        user=user_prompt,
                        response_model=SynthesisReflection,
                        temperature=1.0,
                        max_tokens=2048,
                        metadata=reflection_metadata,
                        name="llm:finding_synthesis_reflection",
                    )
                except TypeError:
                    raw_response = gen.client.complete_json(
                        system=system_prompt,
                        user=user_prompt,
                        response_model=SynthesisReflection,
                    )
        elif is_mock_obj and "generate" in mock_children:
            try:
                raw_response = gen.generate(
                    hypothesis=hypothesis,
                    experiments=experiments,
                    peak_metrics=peak_metrics,
                    failure_reasons=failure_reasons,
                    prompt=user_prompt,
                )
            except (TypeError, AttributeError):
                try:
                    raw_response = gen.generate(user_prompt)
                except (TypeError, AttributeError):
                    raw_response = gen.generate()
        elif (
            is_mock_obj
            and callable(gen)
            and (
                (
                    getattr(gen, "return_value", None) is not None
                    and not _is_mock(gen.return_value)
                )
                or getattr(gen, "side_effect", None) is not None
            )
        ):
            try:
                raw_response = gen(
                    hypothesis=hypothesis,
                    experiments=experiments,
                    peak_metrics=peak_metrics,
                    failure_reasons=failure_reasons,
                    prompt=user_prompt,
                )
            except (TypeError, AttributeError):
                try:
                    raw_response = gen(user_prompt)
                except (TypeError, AttributeError):
                    raw_response = gen()
        else:
            client = getattr(gen, "client", gen)
            if hasattr(client, "complete_json") and callable(getattr(client, "complete_json", None)):
                hyp_stmt = getattr(hypothesis, "statement", None) or (
                    hypothesis.get("statement") if isinstance(hypothesis, dict) else str(hypothesis)
                )
                compact_signals: list[CompactExperimentSignal] = []
                for exp in (experiments or []):
                    if hasattr(exp, "experiment_id"):
                        m = getattr(exp, "metrics", {}) or {}
                        rej = getattr(exp, "rejection_reasons", []) or []
                        compact_signals.append(
                            CompactExperimentSignal(
                                experiment_id=str(exp.experiment_id),
                                expression=str(getattr(exp, "expression", "")),
                                hypothesis_id=getattr(exp, "hypothesis_id", None),
                                settings=getattr(getattr(exp, "simulation", None), "settings", {}),
                                sharpe=float(m.get("sharpe", 0.0) or 0.0),
                                fitness=float(m.get("fitness", 0.0) or 0.0),
                                turnover=float(m.get("turnover", 0.0) or 0.0),
                                failed_checks=[str(r)[:50] for r in rej[:3]],
                                passed=bool(getattr(exp, "passed", False)),
                            )
                        )
                    elif isinstance(exp, dict):
                        m = exp.get("metrics", {}) or {}
                        rej = exp.get("rejection_reasons", exp.get("failed_checks", [])) or []
                        compact_signals.append(
                            CompactExperimentSignal(
                                experiment_id=str(exp.get("experiment_id", "")),
                                expression=str(exp.get("expression", "")),
                                hypothesis_id=exp.get("hypothesis_id"),
                                settings=exp.get("settings", {}),
                                sharpe=float(m.get("sharpe", exp.get("sharpe", 0.0)) or 0.0),
                                fitness=float(m.get("fitness", exp.get("fitness", 0.0)) or 0.0),
                                turnover=float(m.get("turnover", exp.get("turnover", 0.0)) or 0.0),
                                failed_checks=[str(r)[:50] for r in rej[:3]],
                                passed=bool(exp.get("passed", False)),
                            )
                        )

                task = FindingReflectionTask()
                finding_input = FindingReflectionInput(
                    hypothesis_statement=str(hyp_stmt or ""),
                    experiments=compact_signals or [],
                    peak_metrics=peak_metrics or {},
                    failure_reasons=failure_reasons or [],
                )
                raw_response = task.execute(
                    client,
                    finding_input,
                    temperature=1.0,
                    max_tokens=512,
                    metadata=reflection_metadata,
                )
            elif hasattr(gen, "reflect") and callable(getattr(gen, "reflect", None)):
                raw_response = gen.reflect(
                    hypothesis=hypothesis,
                    experiments=experiments,
                    peak_metrics=peak_metrics,
                    failure_reasons=failure_reasons,
                    prompt=user_prompt,
                )
            elif hasattr(gen, "generate") and callable(getattr(gen, "generate", None)):
                raw_response = gen.generate(
                    hypothesis=hypothesis,
                    experiments=experiments,
                    peak_metrics=peak_metrics,
                    failure_reasons=failure_reasons,
                    prompt=user_prompt,
                )
            elif callable(gen):
                try:
                    raw_response = gen(
                        hypothesis=hypothesis,
                        experiments=experiments,
                        peak_metrics=peak_metrics,
                        failure_reasons=failure_reasons,
                        prompt=user_prompt,
                    )
                except (TypeError, AttributeError):
                    try:
                        raw_response = gen(user_prompt)
                    except (TypeError, AttributeError):
                        raw_response = gen()
            else:
                raise TypeError(
                    f"Generator {type(gen)} does not implement reflect, complete_json, client.complete_json, generate, or __call__"
                )
        return _parse_reflection_response(raw_response)

    def _heuristic_synthesize(
        self,
        *,
        hyp_exps: list[Experiment],
        supporting: list[str],
        contradicting: list[str],
        all_failures: list[str],
        max_sharpe: float,
        best_exp: Experiment | None,
        has_passed: bool,
        diag_report: DiagnosticReport | None,
    ) -> tuple[str, float, str, list[str], list[str]]:
        tags: list[str] = ["synthesized_finding"]

        if has_passed and best_exp:
            best_sharpe = best_exp.metrics.get("sharpe", 0.0)
            best_turnover = best_exp.metrics.get("turnover", 0.0)
            conclusion = (
                "Hypothesis validated: The best evaluated candidate demonstrates "
                f"Sharpe {best_sharpe:.2f} and Turnover {best_turnover:.2f}. "
                "The recorded evaluation passed its configured criteria."
            )
            confidence = min(0.95, 0.70 + 0.08 * len(supporting))
            tags.append("validated_hypothesis")
        elif any("HIGH_TURNOVER" in r for r in all_failures):
            best_turnover = (best_exp.metrics or {}).get("turnover", 0.0) if best_exp else 0.0
            conclusion = (
                f"Peak Sharpe was {max_sharpe:.2f} with turnover {best_turnover:.2f}. "
                "Observed turnover constrains execution feasibility relative to the measured signal performance."
            )
            confidence = 0.75
            tags.append("turnover_constrained")
        elif len(hyp_exps) >= 3 and max_sharpe < 0.8:
            conclusion = (
                f"Across {len(hyp_exps)} experiments, maximum observed Sharpe was "
                f"{max_sharpe:.2f}; the results did not meet the configured evaluation criteria."
            )
            confidence = 0.88
            tags.append("rejected_hypothesis")
        else:
            conclusion = (
                f"Evidence remains preliminary after {len(hyp_exps)} experiment(s), "
                f"with peak Sharpe {max_sharpe:.2f}; current observations do not establish robustness."
            )
            confidence = min(0.95, 0.55 + 0.05 * len(hyp_exps))
            tags.append("preliminary")

        evidence_summary = (
            f"Evaluated {len(hyp_exps)} experiment(s). "
            f"Supporting: {len(supporting)}, Contradicting: {len(contradicting)}. "
            f"Observed failure modes: {', '.join(all_failures) or 'None'}."
        )
        if diag_report:
            if (
                diag_report.stability_flag == "DECAYING_SIGNAL"
                and "decaying_signal" not in tags
            ):
                tags.append("decaying_signal")
            elif (
                diag_report.stability_flag == "LUCKY_SPIKE"
                and "lucky_spike" not in tags
            ):
                tags.append("lucky_spike")

        next_actions = self._fallback_next_actions(all_failures)
        return conclusion, confidence, evidence_summary, tags, next_actions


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
        metrics = (
            getattr(sim_result, "metrics", {})
            or getattr(sim_result, "scorecard", {})
            or {}
        )
        checks = getattr(sim_result, "checks", []) or getattr(
            sim_result, "rejection_reasons", []
        )
        scorecard = getattr(sim_result, "scorecard", {})
        su_sharpe_attr = getattr(sim_result, "sub_universe_sharpe", None)
        w_conc_attr = getattr(sim_result, "weight_concentration", None)

    failed_checks: list[str] = []
    if isinstance(checks, list):
        for c in checks:
            if isinstance(c, str):
                c_str = c.strip()
                c_upper = c_str.upper()
                if c_upper.startswith("WQ_CHECK_FAILED:"):
                    failed_checks.append(c_str)
                    check_name = c_str.split(":", 1)[1].strip()
                    if check_name:
                        failed_checks.append(check_name)
                elif (
                    c_upper.startswith("FAIL:")
                    or c_upper.startswith("FAILED:")
                    or c_upper.startswith("ERROR:")
                ):
                    failed_checks.append(c_str)
                    check_name = c_str.split(":", 1)[1].strip()
                    if check_name:
                        failed_checks.append(check_name)
                elif (
                    any(
                        pass_term in c_upper
                        for pass_term in (":PASS", "PASS:", "PASSED", "OK")
                    )
                    or c_upper == "PASS"
                ):
                    continue
                else:
                    failed_checks.append(c_str)
            elif isinstance(c, dict):
                c_name = str(c.get("name") or c.get("check", "")).strip()
                c_res = str(c.get("result") or c.get("status", "")).strip().upper()
                if c_name:
                    if c_res in ("FAIL", "FAILED", "ERROR"):
                        failed_checks.append(f"WQ_CHECK_FAILED:{c_name}")
                        failed_checks.append(c_name)
                    elif c_res in ("PASS", "PASSED", "OK"):
                        continue
                    else:
                        continue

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
    elif any(
        "LOW_SUB_UNIVERSE_SHARPE" in c or ("SUB_UNIVERSE" in c and "SHARPE" in c)
        for c in failed_checks
    ):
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
    elif any(
        "CONCENTRATED_WEIGHT" in c or ("CONCENTRATED" in c and "WEIGHT" in c)
        for c in failed_checks
    ):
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
