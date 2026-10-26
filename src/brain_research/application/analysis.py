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
from brain_research.domain.policy_thresholds import resolve_policy_thresholds
from brain_research.domain.transformations import (
    classify_component_role,
    decompose_signal_components,
    extract_denominator_components,
    has_division_operator,
)
from brain_research.llm_contracts.base import LLMClientProtocol
from brain_research.llm_contracts.constraints import PolicyRequirements
from brain_research.llm_contracts.synthesis import (
    CompactExperimentSignal,
    FindingReflectionInput,
    FindingReflectionTask,
    PriorFindingSummary,
)
from brain_research.llm_contracts.synthesis import (
    SynthesisReflection as SynthesisReflection,
)

MAX_PRIOR_FINDINGS_IN_PROMPT = 3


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


class _FaultAttribution:
    """Method-object form of `AlphaDiagnosticEngine.attribute_faults`: locals become attributes, phases become methods."""

    def __init__(self, owner: "AlphaDiagnosticEngine") -> None:
        self.owner = owner

    def run(
        self,
        expression: str,
        metrics: dict[str, float] | None = None,
        failure_modes: list[str] | None = None,
        catalog_operators: list[str] | None = None,
    ) -> tuple[list[ComponentAttribution], str | None, str | None, str, str]:
        self.expression = expression
        self.catalog_operators = catalog_operators
        self.metrics: dict[str, float] = metrics or {}
        self.failure_modes: list[str] = failure_modes or []
        self.components = decompose_signal_components(self.expression)
        self.has_division = has_division_operator(self.expression)
        self.denominators = (
            extract_denominator_components(self.expression) if self.has_division else []
        )

        self.attributions: list[ComponentAttribution] = []

        self._build_attributions()

        self._resolve_thresholds()

        self._classify_fault_flags()

        # 0. Check for Data Frequency Step Discontinuity & Un-smoothed High Noise
        self._detect_signal_patterns()

        if self.sharpe <= self.settings.inverse_predictability_sharpe_threshold:
            self._fault_inverse_predictability()
        elif self.is_step_fault:
            self._fault_step_discontinuity()
        elif self.is_unsmoothed_sentiment:
            self._fault_unsmoothed_sentiment()
        # 1. Turnover failure (High Turnover)
        elif self.is_high_turnover:
            self._fault_high_turnover()

        # 2. Toxic Denominator failure (Strict AST division & denominator check)
        elif self.is_denom_fault:
            self._fault_unstable_denominator()

        # 3. High Drawdown failure without denominator
        elif self.is_drawdown_fault:
            self._fault_high_drawdown()

        # 4. Low Turnover failure (Stagnant signal)
        elif self.is_low_turnover:
            self._fault_low_turnover()

        # 6. Near-Miss Fitness Bottleneck (High Sharpe, Near-Miss Fitness due to Turnover Churn)
        elif (
            self.sharpe >= resolve_policy_thresholds(None, self.settings).min_sharpe
            and self.settings.near_miss_fitness_min
            <= self.metrics.get("fitness", 0.0)
            <= self.settings.near_miss_fitness_max
            and (
                self.turnover > self.settings.churn_turnover_extreme
                or (
                    self.turnover > self.settings.churn_turnover_tier3_threshold
                    and (
                        self.sharpe < self.settings.churn_tier3_min_sharpe
                        or self.metrics.get("margin", 0.0)
                        < self.settings.margin_tier3_min
                    )
                )
                or (
                    self.settings.churn_turnover_tier2_threshold
                    < self.turnover
                    <= self.settings.churn_turnover_tier3_threshold
                    and self.metrics.get("margin", 0.0) < self.settings.margin_tier2_min
                )
                or (
                    self.settings.churn_turnover_tier1_threshold
                    < self.turnover
                    <= self.settings.churn_turnover_tier2_threshold
                    and self.metrics.get("margin", 0.0)
                    < self.settings.margin_tier_floor
                )
            )
        ):
            self._fault_near_miss_churn()

        # 7. Low Sharpe failure
        elif self.sharpe < self.settings.screening_min_sharpe or any(
            "SHARPE" in m for m in self.failure_modes
        ):
            self._fault_unverified_sharpe()

        return (
            self.attributions,
            self.fault_culprit,
            self.fault_reason,
            self.root_cause_attribution,
            self.actionable_prescription,
        )

    def _build_attributions(self) -> None:
        """Attribute each signal component to a role."""
        for self.c in self.components:
            self.norm = self.c.strip()
            self.is_wrapper = self.norm.startswith(
                (
                    "group_neutralize",
                    "group_rank",
                    "group_zscore",
                    "group_mean",
                    "group_scale",
                    "rank(",
                )
            )
            self.is_denom = (
                self.has_division
                and not self.is_wrapper
                and (
                    self.norm in self.denominators
                    or any(self.norm == d or self.norm in d for d in self.denominators)
                    or self.norm in {"cap", "market_cap", "sharesout"}
                    or self.norm.endswith("/ cap")
                    or self.norm.endswith(", cap)")
                    or (
                        "divide(" in self.expression
                        and self.expression.endswith(f", {self.norm})")
                    )
                )
            )
            self.role = classify_component_role(self.norm, is_denominator=self.is_denom)
            self.attributions.append(
                ComponentAttribution(
                    component_expression=self.norm,
                    role=self.role,
                    turnover_contribution=0.0,
                    sharpe_contribution=0.0,
                    is_fault_culprit=False,
                    fault_reason=None,
                    actionable_prescription=None,
                )
            )

    def _resolve_thresholds(self) -> None:
        """Read the observed metrics and the policy thresholds."""
        from brain_research.config import load_settings

        self.settings = load_settings()

        self.fault_culprit: str | None = None
        self.fault_reason: str | None = None
        self.root_cause_attribution = (
            "No component fault detected. Signal operates within risk tolerances."
        )
        self.actionable_prescription = "No component fault detected."

        self.turnover = self.metrics.get("turnover", 0.0)
        self.sharpe = self.metrics.get("sharpe", 0.0)
        self.drawdown = self.metrics.get("drawdown", 0.0)

        self.thresholds = resolve_policy_thresholds(None, self.settings)
        self.max_to_threshold = self.thresholds.max_turnover
        self.min_to_threshold = self.thresholds.min_turnover
        self.max_dd_threshold = float(self.settings.evaluation_max_drawdown or 0.25)

    def _classify_fault_flags(self) -> None:
        """Flag turnover, denominator and drawdown failures from metrics and failure modes."""
        self.is_high_turnover = (
            self.turnover > self.max_to_threshold
            or "HIGH_TURNOVER" in self.failure_modes
            or any("HIGH_TURNOVER" in m for m in self.failure_modes)
            or "THRESHOLD_FAILED:max_turnover" in self.failure_modes
            or (
                "THRESHOLD_FAILED:turnover" in self.failure_modes
                and self.turnover > self.max_to_threshold
            )
        )

        self.denom_candidates = [
            a
            for a in self.attributions
            if self.has_division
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
                or a.component_expression in self.denominators
                or any(
                    a.component_expression == d or a.component_expression in d
                    for d in self.denominators
                )
            )
        ]

        self.is_denom_fault = (
            self.has_division
            and len(self.denom_candidates) > 0
            and (
                self.drawdown > self.max_dd_threshold
                or any("DRAWDOWN" in m or "MARGIN" in m for m in self.failure_modes)
                or any(a.role == "Noise / Toxic Denominator" for a in self.attributions)
            )
        )

        self.is_drawdown_fault = self.drawdown > self.max_dd_threshold or any(
            "DRAWDOWN" in m or "MARGIN" in m for m in self.failure_modes
        )

        self.is_low_turnover = (
            (0.0 < self.turnover <= self.min_to_threshold)
            or "LOW_TURNOVER" in self.failure_modes
            or any("LOW_TURNOVER" in m for m in self.failure_modes)
            or "THRESHOLD_FAILED:min_turnover" in self.failure_modes
            or (
                "THRESHOLD_FAILED:turnover" in self.failure_modes
                and self.turnover <= self.min_to_threshold
            )
        )

    def _detect_signal_patterns(self) -> None:
        """Detect step discontinuity and unsmoothed sentiment patterns."""
        self.step_match = re.search(
            r"(?:ts_delta|ts_zscore|delta)\s*\(\s*([^,]+)\s*,\s*(\d+)\s*\)",
            self.expression,
        )
        self.is_step_fault = False
        self.step_culprit = None
        self.step_window = None
        if self.step_match:
            self.target_field = self.step_match.group(1).strip()
            self.w_size = int(self.step_match.group(2))
            from brain_research.domain.catalog_data import infer_field_frequency

            if (
                self.w_size <= 40
                and infer_field_frequency(self.target_field) == "quarterly"
            ):
                if (
                    self.sharpe < 0.50
                    or any("CONCENTRATED" in m.upper() for m in self.failure_modes)
                    or self.drawdown > 0.25
                ):
                    self.is_step_fault = True
                    self.step_culprit = self.target_field
                    self.step_window = self.w_size

        self.snt_match = re.search(
            r"\b(snt_[a-zA-Z0-9_]+|social_[a-zA-Z0-9_]+|news_[a-zA-Z0-9_]+)\b",
            self.expression,
        )
        self.has_smoothing = any(
            op in self.expression
            for op in ("ts_mean", "ts_decay", "ts_average", "ts_smooth")
        )
        self.is_unsmoothed_sentiment = bool(
            self.snt_match
            and not self.has_smoothing
            and (
                self.turnover > 0.15
                or "HIGH_TURNOVER" in self.failure_modes
                or self.sharpe < 0.50
            )
        )

    def _fault_inverse_predictability(self) -> None:
        """Apply branch: fault inverse predictability."""
        self.fault_culprit = "STRONG_INVERSE_PREDICTABILITY"
        self.fault_reason = "STRONG_INVERSE_PREDICTABILITY"
        self.root_cause_attribution = f"Observed Sharpe ({self.sharpe:.2f}) is strongly negative, exhibiting high inverse predictability."
        self.actionable_prescription = f"Observed Sharpe ({self.sharpe:.2f}) indicates strong negative predictive power."
        for a in self.attributions:
            a.is_fault_culprit = True
            a.fault_reason = self.fault_reason
            a.actionable_prescription = self.actionable_prescription

    def _fault_step_discontinuity(self) -> None:
        """Apply branch: fault step discontinuity."""
        self.fault_reason = "DATA_FREQUENCY_STEP_DISCONTINUITY"
        self.fault_culprit = self.step_culprit
        self.root_cause_attribution = (
            f"Step discontinuity detected in quarterly signal '{self.step_culprit}' under short {self.step_window}-day window "
            f"(observed turnover: {self.turnover:.2f})."
        )
        self.actionable_prescription = f"Observed turnover ({self.turnover:.2f}) reflects high daily variation from short-window quarterly field '{self.step_culprit}'."
        for a in self.attributions:
            if self.step_culprit and self.step_culprit in a.component_expression:
                a.is_fault_culprit = True
                a.fault_reason = self.fault_reason
                a.actionable_prescription = self.actionable_prescription

    def _fault_unsmoothed_sentiment(self) -> None:
        """Apply branch: fault unsmoothed sentiment."""
        self.snt_field = self.snt_match.group(1) if self.snt_match else "sentiment"
        self.fault_reason = "UNSMOOTHED_HIGH_NOISE_SIGNAL"
        self.fault_culprit = self.snt_field
        self.root_cause_attribution = (
            f"High-frequency sentiment signal '{self.snt_field}' exhibits rapid daily variation, "
            f"generating high observed turnover ({self.turnover:.2f}) vs maximum policy limit."
        )
        self.actionable_prescription = (
            f"Observed turnover ({self.turnover:.2f}) exceeds policy maximum limit. "
            f"Signal variation is concentrated in high-frequency daily components of '{self.snt_field}'."
        )
        for a in self.attributions:
            if self.snt_field in a.component_expression:
                a.is_fault_culprit = True
                a.fault_reason = self.fault_reason
                a.actionable_prescription = self.actionable_prescription

    def _fault_high_turnover(self) -> None:
        """Apply branch: fault high turnover."""
        self.propensities = [
            self.owner.estimate_turnover_propensity(a.component_expression)
            for a in self.attributions
        ]
        self.tot_prop = sum(self.propensities)
        for a, self.p in zip(self.attributions, self.propensities):
            a.turnover_contribution = (
                round(self.p / self.tot_prop, 2)
                if self.tot_prop > 0
                else round(1.0 / len(self.attributions), 2)
            )

        self.max_idx = self.propensities.index(max(self.propensities))
        self.culprit_attr = self.attributions[self.max_idx]
        self.culprit_attr.is_fault_culprit = True
        self.culprit_attr.fault_reason = "HIGH_TURNOVER_DRIVER"
        self.fault_culprit = self.culprit_attr.component_expression
        self.fault_reason = "HIGH_TURNOVER_DRIVER"

        self.pct = self.culprit_attr.turnover_contribution * 100
        self.root_cause_attribution = (
            f"High turnover is driven by sub-term '{self.fault_culprit}' "
            f"(Daily turnover contribution ~ {self.pct:.0f}%)."
        )
        self.actionable_prescription = (
            f"Observed turnover ({self.turnover:.2f}) exceeds policy limit. "
            f"Sub-term '{self.fault_culprit}' contributes ~{self.pct:.0f}% of total daily turnover."
        )
        self.culprit_attr.actionable_prescription = self.actionable_prescription

    def _fault_unstable_denominator(self) -> None:
        """Apply branch: fault unstable denominator."""
        self.culprit_attr = self.denom_candidates[0]
        self.culprit_attr.is_fault_culprit = True
        self.culprit_attr.fault_reason = "UNSTABLE_DENOMINATOR"
        self.fault_culprit = self.culprit_attr.component_expression
        self.fault_reason = "UNSTABLE_DENOMINATOR"

        self.root_cause_attribution = f"Instability/Drawdown is driven by unconstrained denominator '{self.fault_culprit}' approaching zero."
        self.actionable_prescription = f"Denominator sub-term '{self.fault_culprit}' approaches zero values, creating magnitude instability and elevated drawdown."
        self.culprit_attr.actionable_prescription = self.actionable_prescription

    def _fault_high_drawdown(self) -> None:
        """Apply branch: fault high drawdown."""
        self.non_norm = [
            a for a in self.attributions if a.role != "Normalizer / Filter"
        ]
        self.candidates = self.non_norm if self.non_norm else self.attributions
        self.propensities = [
            self.owner.estimate_turnover_propensity(a.component_expression)
            for a in self.candidates
        ]
        self.max_idx = self.propensities.index(max(self.propensities))
        self.culprit_attr = self.candidates[self.max_idx]
        self.culprit_attr.is_fault_culprit = True
        self.culprit_attr.fault_reason = "HIGH_DRAWDOWN_VOLATILITY"
        self.fault_culprit = self.culprit_attr.component_expression
        self.fault_reason = "HIGH_DRAWDOWN_VOLATILITY"

        self.root_cause_attribution = f"High drawdown ({self.drawdown:.1%}) is driven by unhedged volatility in sub-term '{self.fault_culprit}'."
        self.actionable_prescription = (
            f"Observed drawdown ({self.drawdown:.1%}) exceeds risk policy limits. "
            f"Sub-term '{self.fault_culprit}' exhibits high cross-sectional unhedged variance."
        )
        self.culprit_attr.actionable_prescription = self.actionable_prescription

    def _fault_low_turnover(self) -> None:
        """Apply branch: fault low turnover."""
        self.propensities = [
            self.owner.estimate_turnover_propensity(a.component_expression)
            for a in self.attributions
        ]
        self.min_idx = self.propensities.index(min(self.propensities))
        self.culprit_attr = self.attributions[self.min_idx]
        self.culprit_attr.is_fault_culprit = True
        self.culprit_attr.fault_reason = "LOW_TURNOVER_STAGNATION"
        self.fault_culprit = self.culprit_attr.component_expression
        self.fault_reason = "LOW_TURNOVER_STAGNATION"

        self.root_cause_attribution = f"Low turnover ({self.turnover:.2f}) is driven by persistent sub-term '{self.fault_culprit}'."
        self.actionable_prescription = (
            f"Observed turnover ({self.turnover:.2f}) is below minimum policy threshold. "
            f"Sub-term '{self.fault_culprit}' exhibits high temporal persistence across trading days."
        )
        self.culprit_attr.actionable_prescription = self.actionable_prescription

    def _fault_near_miss_churn(self) -> None:
        """Apply branch: fault near miss churn."""
        self.culprit_attr = self.attributions[0]
        self.culprit_attr.is_fault_culprit = True
        self.culprit_attr.fault_reason = "NEAR_MISS_FITNESS_TURNOVER_CHURN"
        self.fault_culprit = "NEAR_MISS_FITNESS_TURNOVER_CHURN"
        self.fault_reason = "NEAR_MISS_FITNESS_TURNOVER_CHURN"
        self.fitness_val = self.metrics.get("fitness", 0.0)
        self.margin_val = self.metrics.get("margin", 0.0)

        self.policy_limits = resolve_policy_thresholds(None, self.settings)
        self.root_cause_attribution = f"Alpha achieves high Sharpe ({self.sharpe:.2f} >= {self.policy_limits.min_sharpe:.2f}) but misses Fitness ({self.fitness_val:.2f} < {self.policy_limits.min_fitness:.2f}) due to elevated turnover ({self.turnover:.2%}) relative to trade margin ({self.margin_val * 10000:.1f} bps)."
        self.actionable_prescription = (
            f"Observed Sharpe ({self.sharpe:.2f}) meets the policy minimum, but Fitness ({self.fitness_val:.2f}) is below {self.policy_limits.min_fitness:.2f} "
            f"at turnover {self.turnover:.2%} with trade margin {self.margin_val * 10000:.1f} bps."
        )
        self.culprit_attr.actionable_prescription = self.actionable_prescription

    def _fault_unverified_sharpe(self) -> None:
        """Apply branch: fault unverified sharpe."""
        self.fault_culprit = None
        self.fault_reason = "UNVERIFIED_COMPONENT_CAUSE"
        self.root_cause_attribution = f"Observed whole-expression Sharpe {self.sharpe:.2f} is below the hurdle; component-level causes remain unverified."
        self.actionable_prescription = (
            "Component-level cause is unverified for this whole-expression failure."
        )


class _SubperiodStability:
    """Method-object form of `AlphaDiagnosticEngine.analyze_subperiod_stability`: locals become attributes, phases become methods."""

    def __init__(self, owner: "AlphaDiagnosticEngine") -> None:
        self.owner = owner

    def run(
        self,
        yearly_stats: dict[str, Any] | None = None,
        pnl_series: list[float] | None = None,
        metrics: dict[str, float] | None = None,
    ) -> SubperiodPerformance:
        self.yearly_stats = yearly_stats
        self.pnl_series = pnl_series
        self.metrics = metrics
        self._collect_period_sharpes()

        self.sorted_years = sorted(self.yearly_sharpe.keys())
        self.n_years = len(self.sorted_years)
        if self.n_years == 0:
            return SubperiodPerformance(
                yearly_sharpe={},
                positive_years_ratio=0.0,
                prior_sharpe=0.0,
                recent_sharpe=0.0,
                decay_rate=0.0,
                stability_flag="STATIONARY_SIGNAL",
                details="No sub-period breakdown available.",
                monthly_pnl=self.pnl_series or [],
            )

        self.sharpes = [self.yearly_sharpe[y] for y in self.sorted_years]
        self.pos_years = sum(1 for s in self.sharpes if s > 0)
        self.pos_ratio = self.pos_years / self.n_years

        # Lucky spike detection
        self._detect_spike()

        # Decay detection
        self._split_periods()

        self.decay_rate = (
            max(0.0, (self.prior_sharpe - self.recent_sharpe) / self.prior_sharpe)
            if self.prior_sharpe > 0
            else 0.0
        )

        if self.is_spike:
            self.flag = "LUCKY_SPIKE"
            self.details = self.spike_reason
        elif (self.decay_rate >= 0.35 and self.prior_sharpe >= 0.80) or (
            self.recent_sharpe < 0.80 and self.prior_sharpe >= 1.25
        ):
            self.flag = "DECAYING_SIGNAL"
            self.details = f"Sharpe in {self.recent_span} dropped to {self.recent_sharpe:.2f} vs {self.prior_sharpe:.2f} in {self.prior_span}"
        else:
            self.flag = "STATIONARY_SIGNAL"
            self.details = (
                f"Consistent performance across {self.n_years} periods "
                f"(positive years ratio: {self.pos_ratio:.1%}, average Sharpe: {sum(self.sharpes) / self.n_years:.2f})"
            )

        return SubperiodPerformance(
            yearly_sharpe=self.yearly_sharpe,
            positive_years_ratio=round(self.pos_ratio, 2),
            prior_sharpe=round(self.prior_sharpe, 2),
            recent_sharpe=round(self.recent_sharpe, 2),
            decay_rate=round(self.decay_rate, 2),
            stability_flag=self.flag,
            details=self.details,
            monthly_pnl=self.pnl_series or [],
        )

    def _collect_period_sharpes(self) -> None:
        """Collect yearly Sharpes from stats, metrics or 252-day PnL chunks."""
        self.yearly_sharpe: dict[str, float] = {}

        if self.yearly_stats:
            for y, self.val in self.yearly_stats.items():
                if isinstance(self.val, dict):
                    self.yearly_sharpe[str(y)] = float(self.val.get("sharpe", 0.0))
                else:
                    self.yearly_sharpe[str(y)] = float(self.val)

        if not self.yearly_sharpe and self.metrics:
            for self.k, self.v in self.metrics.items():
                if (
                    self.k.startswith("sharpe_")
                    and len(self.k) == 11
                    and self.k[7:].isdigit()
                ):
                    self.yearly_sharpe[self.k[7:]] = float(self.v)
                elif self.k.startswith("yearly_sharpe_") and self.k[14:].isdigit():
                    self.yearly_sharpe[self.k[14:]] = float(self.v)

        if not self.yearly_sharpe and self.pnl_series and len(self.pnl_series) >= 252:
            self.chunk_size = 252
            self.num_chunks = len(self.pnl_series) // self.chunk_size
            for self.idx in range(self.num_chunks):
                self.chunk = self.pnl_series[
                    self.idx * self.chunk_size : (self.idx + 1) * self.chunk_size
                ]
                self.mean_p = sum(self.chunk) / len(self.chunk)
                self.var_p = sum((p - self.mean_p) ** 2 for p in self.chunk) / max(
                    1, len(self.chunk) - 1
                )
                self.std_p = self.var_p**0.5
                self.c_sharpe = (
                    (self.mean_p / self.std_p) * (252**0.5)
                    if self.std_p > 1e-9
                    else 0.0
                )
                self.yearly_sharpe[f"period_{self.idx + 1}"] = round(self.c_sharpe, 2)

    def _detect_spike(self) -> None:
        """Detect lucky spikes from PnL concentration or one dominant year."""
        self.is_spike = False
        self.spike_reason = ""
        if self.pnl_series and len(self.pnl_series) >= 6:
            self.pos_pnl = [p for p in self.pnl_series if p > 0]
            if self.pos_pnl:
                self.top2 = sum(sorted(self.pos_pnl, reverse=True)[:2])
                self.tot_pos = sum(self.pos_pnl)
                if self.tot_pos > 0 and (self.top2 / self.tot_pos) >= 0.65:
                    self.is_spike = True
                    self.spike_reason = f"Top 2 periods account for {self.top2 / self.tot_pos:.1%} of total positive PnL"

        if not self.is_spike and self.n_years >= 3:
            self.pos_sharpes = [s for s in self.sharpes if s > 0]
            if self.pos_sharpes:
                self.tot_pos_s = sum(self.pos_sharpes)
                self.max_s = max(self.pos_sharpes)
                if (
                    self.tot_pos_s > 0
                    and (self.max_s / self.tot_pos_s) >= 0.70
                    and self.pos_ratio <= 0.40
                ):
                    self.is_spike = True
                    self.spike_reason = (
                        f"Sharpe heavily concentrated in single year ({self.max_s:.2f}) "
                        f"while {self.n_years - len(self.pos_sharpes)} years are non-positive"
                    )

    def _split_periods(self) -> None:
        """Split years into prior and recent windows and summarize them."""
        if self.n_years >= 5:
            self.recent_years = self.sorted_years[-3:]
            self.prior_years = self.sorted_years[:-3]
        elif self.n_years >= 4:
            self.recent_years = self.sorted_years[-2:]
            self.prior_years = self.sorted_years[:-2]
        elif self.n_years >= 2:
            self.split_idx = self.n_years // 2
            self.prior_years = self.sorted_years[: self.split_idx]
            self.recent_years = self.sorted_years[self.split_idx :]
        else:
            self.prior_years = self.sorted_years
            self.recent_years = self.sorted_years

        self.prior_sharpe = sum(self.yearly_sharpe[y] for y in self.prior_years) / len(
            self.prior_years
        )
        self.recent_sharpe = sum(
            self.yearly_sharpe[y] for y in self.recent_years
        ) / len(self.recent_years)
        self.prior_span = (
            f"{self.prior_years[0]}-{self.prior_years[-1]}"
            if len(self.prior_years) > 1
            else self.prior_years[0]
        )
        self.recent_span = (
            f"{self.recent_years[0]}-{self.recent_years[-1]}"
            if len(self.recent_years) > 1
            else self.recent_years[0]
        )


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
        return _SubperiodStability(self).run(
            yearly_stats=yearly_stats, pnl_series=pnl_series, metrics=metrics
        )

    def attribute_faults(
        self,
        expression: str,
        metrics: dict[str, float] | None = None,
        failure_modes: list[str] | None = None,
        catalog_operators: list[str] | None = None,
    ) -> tuple[list[ComponentAttribution], str | None, str | None, str, str]:
        """Decompose signal and attribute failure root-cause to sub-components."""
        return _FaultAttribution(self).run(
            expression=expression,
            metrics=metrics,
            failure_modes=failure_modes,
            catalog_operators=catalog_operators,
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


class _ExperimentAnalysis:
    """Method-object form of `ExperimentAnalyzer.analyze`: locals become attributes, phases become methods."""

    def __init__(self, owner: "ExperimentAnalyzer") -> None:
        self.owner = owner

    def run(
        self,
        experiment: Experiment,
        *,
        prior_experiments: list[Experiment] | None = None,
        hypothesis: ResearchHypothesis | None = None,
        yearly_stats: dict[str, Any] | None = None,
        pnl_series: list[float] | None = None,
        policy: Any | None = None,
    ) -> ExperimentAnalysisResult:
        self.experiment = experiment
        self.prior_experiments = prior_experiments
        self.hypothesis = hypothesis
        self.yearly_stats = yearly_stats
        self.pnl_series = pnl_series
        self.policy = policy
        self._resolve_policy()

        self._observe_metrics()

        # 2. Compare against parent/prior experiments
        self._compare_with_parent()

        # Quantitative feature importance & sub-component ablation diagnosis
        self.diagnostic_report = self.owner.diagnostic_engine.diagnose(
            self.experiment,
            prior_experiments=self.prior_experiments,
            yearly_stats=self.yearly_stats,
            pnl_series=self.pnl_series,
        )
        if (
            self.diagnostic_report.fault_culprit
            and self.diagnostic_report.root_cause_attribution
        ):
            self.observations.append(self.diagnostic_report.root_cause_attribution)
        if self.diagnostic_report.stability_flag != "STATIONARY_SIGNAL":
            self.observations.append(
                f"Cycle stability: {self.diagnostic_report.stability_flag} ({self.diagnostic_report.stability_summary})"
            )

        self.summary = (
            f"Alpha '{self.experiment.expression}' ({self.experiment.experiment_type.value}): "
            f"Sharpe={self.sharpe:.2f}, Turnover={self.turnover:.2f}, Fitness={self.fitness:.2f}. "
            f"Status={'PASSED' if self.passed else 'REJECTED'}. "
            f"Observations: {'; '.join(self.observations)}."
        )
        if self.diagnostic_report and self.diagnostic_report.formatted_report:
            self.summary = (
                f"{self.summary}\n\n{self.diagnostic_report.formatted_report}"
            )

        return ExperimentAnalysisResult(
            experiment_id=self.experiment.experiment_id,
            candidate_id=self.experiment.candidate.candidate_id,
            hypothesis_id=self.experiment.hypothesis_id,
            metrics=self.metrics,
            passed=self.passed,
            key_observations=self.observations,
            failure_modes=self.failure_modes,
            trend_vs_parent=self.trend,
            analysis_summary=self.summary,
            diagnostic_report=self.diagnostic_report,
        )

    def _resolve_policy(self) -> None:
        """Read experiment metrics and resolve the policy thresholds."""
        self.metrics = self.experiment.metrics
        self.reasons = self.experiment.rejection_reasons
        self.passed = (
            self.experiment.evaluation.passed if self.experiment.evaluation else False
        )
        self.observations: list[str] = []
        self.failure_modes: list[str] = []

        self.sharpe = self.metrics.get("sharpe", 0.0)
        self.turnover = self.metrics.get("turnover", 0.0)
        self.fitness = self.metrics.get("fitness", 0.0)

        # 1. Classify metrics dynamically against evaluation policy
        self.target_policy = (
            self.policy
            or getattr(self.experiment, "policy", None)
            or (
                getattr(self.experiment.evaluation, "policy", None)
                if hasattr(self.experiment, "evaluation") and self.experiment.evaluation
                else None
            )
        )
        self.policy_thresholds = resolve_policy_thresholds(self.target_policy)
        self.min_sh = self.policy_thresholds.min_sharpe
        self.min_fit = self.policy_thresholds.min_fitness
        self.max_to = self.policy_thresholds.max_turnover
        self.hurdle_sh = float(
            getattr(self.target_policy, "screening_min_sharpe", None) or 0.80
        )

    def _observe_metrics(self) -> None:
        """Record Sharpe, turnover and fitness observations and failure modes."""
        if self.sharpe >= self.min_sh:
            self.observations.append(
                f"Strong information ratio (Sharpe: {self.sharpe:.2f} >= {self.min_sh:.2f})"
            )
        elif self.sharpe >= self.hurdle_sh:
            self.observations.append(
                f"Moderate signal strength (Sharpe: {self.sharpe:.2f})"
            )
        else:
            self.observations.append(
                f"Weak signal strength (Sharpe: {self.sharpe:.2f} < {self.hurdle_sh:.2f})"
            )
            self.failure_modes.append("LOW_SHARPE")

        if self.turnover > self.max_to:
            self.observations.append(
                f"High portfolio turnover ({self.turnover:.2f} > {self.max_to:.2f})"
            )
            self.failure_modes.append("HIGH_TURNOVER")
        elif self.turnover > 0.0:
            self.observations.append(
                f"Acceptable turnover ({self.turnover:.2f} <= {self.max_to:.2f})"
            )

        if self.fitness >= self.min_fit:
            self.observations.append(
                f"Good model fitness ({self.fitness:.2f} >= {self.min_fit:.2f})"
            )
        elif self.fitness > 0.0:
            self.observations.append(
                f"Sub-optimal fitness ({self.fitness:.2f} < {self.min_fit:.2f})"
            )

        # Include explicit external check failures
        for self.r in self.reasons:
            if self.r not in self.failure_modes:
                self.failure_modes.append(self.r)

    def _compare_with_parent(self) -> None:
        """Compare against the parent experiment to determine the trend."""
        self.trend = "initial"
        if self.experiment.parent_experiment_id and self.prior_experiments:
            self.parent = next(
                (
                    e
                    for e in self.prior_experiments
                    if e.experiment_id == self.experiment.parent_experiment_id
                ),
                None,
            )
            if self.parent and self.parent.metrics:
                self.p_sharpe = self.parent.metrics.get("sharpe", 0.0)
                self.p_turnover = self.parent.metrics.get("turnover", 0.0)

                self.sharpe_diff = self.sharpe - self.p_sharpe
                self.turnover_diff = self.turnover - self.p_turnover

                if self.turnover_diff < -0.10 and self.sharpe >= self.p_sharpe - 0.2:
                    self.observations.append(
                        f"Smoothing reduced turnover from {self.p_turnover:.2f} "
                        f"to {self.turnover:.2f} while preserving signal"
                    )
                    self.trend = "improved"
                elif self.sharpe_diff > 0.2:
                    self.observations.append(
                        f"Sharpe improved by +{self.sharpe_diff:.2f} vs parent"
                    )
                    self.trend = "improved"
                elif self.sharpe_diff < -0.3:
                    self.observations.append(
                        f"Signal deteriorated by {self.sharpe_diff:.2f} vs parent"
                    )
                    self.trend = "degraded"
                else:
                    self.trend = "neutral"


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
        policy: Any | None = None,
    ) -> ExperimentAnalysisResult:
        return _ExperimentAnalysis(self).run(
            experiment=experiment,
            prior_experiments=prior_experiments,
            hypothesis=hypothesis,
            yearly_stats=yearly_stats,
            pnl_series=pnl_series,
            policy=policy,
        )


logger = logging.getLogger(__name__)


def _build_reflection_input(
    *,
    hypothesis: ResearchHypothesis,
    experiments: list[Experiment],
    peak_metrics: dict[str, Any],
    failure_reasons: list[str],
    diag_report: DiagnosticReport | None = None,
    prior_findings: list[ResearchFinding] | None = None,
    policy: Any | None = None,
) -> FindingReflectionInput:
    """Single typed reflection context shared by the contract task and legacy generator path."""
    return FindingReflectionInput(
        hypothesis_id=hypothesis.hypothesis_id,
        hypothesis_statement=str(hypothesis.statement or ""),
        hypothesis_rationale=str(hypothesis.rationale or ""),
        experiments=[
            CompactExperimentSignal.from_experiment(exp) for exp in experiments or []
        ],
        peak_metrics=peak_metrics or {},
        failure_reasons=list(failure_reasons or []),
        policy=PolicyRequirements.from_policy(policy),
        stability_flag=(diag_report.stability_flag if diag_report else None),
        prior_findings=[
            PriorFindingSummary(
                finding_id=f.finding_id,
                conclusion=f.conclusion,
                failure_mode=f.failure_mode,
                tags=list(f.tags),
            )
            for f in (prior_findings or [])[-MAX_PRIOR_FINDINGS_IN_PROMPT:]
        ],
    )


def _build_reflection_prompt(**kwargs: Any) -> tuple[str, str]:
    task = FindingReflectionTask()
    payload = _build_reflection_input(**kwargs)
    return task.build_system_prompt(payload), task.build_user_prompt(payload)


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
    conclusion_val = getattr(raw, "conclusion", None)
    if isinstance(conclusion_val, str) and conclusion_val.strip():
        return SynthesisReflection(
            conclusion=conclusion_val.strip(),
            confidence=float(getattr(raw, "confidence", 0.7)),
            evidence_summary=str(getattr(raw, "evidence_summary", "")),
            tags=list(getattr(raw, "tags", [])),
        )

    raise ValueError(f"Unrecognized reflection response format: {type(raw)}")


class _FindingSynthesis:
    """Method-object form of `FindingSynthesizer.synthesize`: locals become attributes, phases become methods."""

    def __init__(self, owner: "FindingSynthesizer") -> None:
        self.owner = owner

    def run(
        self,
        hypothesis: ResearchHypothesis,
        experiments: list[Experiment],
        *,
        prior_findings: list[ResearchFinding] | None = None,
        policy: Any | None = None,
        trace_metadata: dict[str, Any] | None = None,
    ) -> ResearchFinding | None:
        self.hypothesis = hypothesis
        self.experiments = experiments
        self.prior_findings = prior_findings
        self.policy = policy
        self.trace_metadata = trace_metadata
        self.hyp_exps = [
            e
            for e in self.experiments
            if e.hypothesis_id == self.hypothesis.hypothesis_id
        ]
        if not self.hyp_exps:
            return None

        self._tally_experiments()
        # Collect diagnostic report from key experiment
        self._diagnose_best_experiment()
        self._reflect()
        self._resolve_finding_text()

        self._derive_directive_and_category()

        return ResearchFinding(
            finding_id=f"finding-{self.finding_id_hash}",
            hypothesis_id=self.hypothesis.hypothesis_id,
            hypothesis_statement=self.hypothesis.statement,
            conclusion=self.conclusion,
            confidence=round(max(0.0, min(1.0, self.confidence)), 2),
            evidence_summary=self.evidence_summary,
            supporting_experiments=self.supporting,
            contradicting_experiments=self.contradicting,
            failure_patterns=self.all_failures,
            recommended_next_actions=self.next_actions,
            tags=self.tags,
            category=self.finding_category,
            parent_experiment_id=self.best_exp.experiment_id if self.best_exp else None,
            root_cause_code=self.root_cause_code,
            evidence_experiment_ids=self.evidence_experiment_ids,
            target_fields=self.owner._catalogued_fields_for_expression(
                self.best_exp.expression if self.best_exp else None
            ),
            branch_directives=self.directive.branches,
            stop_rule=(
                "close_failure_basin_after_two_non_improving_rounds"
                if self.directive.stop
                else None
            ),
            history_count=len(self.hyp_exps),
            created_at=utc_now(),
        )

    def _tally_experiments(self) -> None:
        """Tally supporting/contradicting experiments, failures and the best Sharpe."""
        self.active_policy = self.policy or self.owner.policy

        self.supporting: list[str] = []
        self.contradicting: list[str] = []
        self.all_failures: list[str] = []

        self.max_sharpe: float = float("-inf")
        self.best_exp: Experiment | None = None
        self.has_passed = False

        for self.exp in self.hyp_exps:
            self.metrics = self.exp.metrics or {}
            self.sharpe = self.metrics.get("sharpe", float("-inf"))
            self.passed = self.exp.evaluation.passed if self.exp.evaluation else False

            if self.passed:
                self.supporting.append(self.exp.experiment_id)
                self.has_passed = True
            elif (
                self.sharpe < 0.8
                or "THRESHOLD_FAILED:sharpe" in self.exp.rejection_reasons
                or any("SHARPE" in r for r in self.exp.rejection_reasons)
            ):
                self.contradicting.append(self.exp.experiment_id)

            if self.sharpe > self.max_sharpe or self.best_exp is None:
                self.max_sharpe = self.sharpe
                self.best_exp = self.exp

            for self.reason in self.exp.rejection_reasons:
                if self.reason not in self.all_failures:
                    self.all_failures.append(self.reason)

        if self.max_sharpe == float("-inf"):
            self.max_sharpe = 0.0
            self.best_exp = self.hyp_exps[0] if self.hyp_exps else None

    def _diagnose_best_experiment(self) -> None:
        """Diagnose the best experiment and gather peak metrics."""
        self.target_exp = self.best_exp or self.hyp_exps[-1]
        self.catalog_operators = self.owner._get_catalog_operators()
        self.diag_engine = AlphaDiagnosticEngine(
            catalog_operators=self.catalog_operators
        )
        self.diag_report = self.diag_engine.diagnose(self.target_exp)
        self.owner.last_diagnostic_report = self.diag_report

        self.best_metrics = (self.best_exp.metrics or {}) if self.best_exp else {}
        self.peak_metrics: dict[str, Any] = {
            "max_sharpe": round(self.max_sharpe, 4),
            "best_turnover": round(self.best_metrics.get("turnover", 0.0), 4),
            "best_fitness": round(self.best_metrics.get("fitness", 0.0), 4),
            "total_experiments": len(self.hyp_exps),
            "supporting_count": len(self.supporting),
            "contradicting_count": len(self.contradicting),
            "has_passed": self.has_passed,
        }

        self.active_unresolved_failures = self.owner._get_unresolved_failure_reasons(
            self.hyp_exps
        )

    def _reflect(self) -> None:
        """Reflect through the generator; flag unverified mechanism claims."""
        self.reflection: SynthesisReflection | None = None
        self.unverified_claim_detected = False
        if self.owner.generator is not None:
            try:
                self.reflection = self.owner._reflect_with_generator(
                    hypothesis=self.hypothesis,
                    experiments=self.hyp_exps,
                    peak_metrics=self.peak_metrics,
                    failure_reasons=self.active_unresolved_failures,
                    diag_report=self.diag_report,
                    prior_findings=self.prior_findings,
                    policy=self.active_policy,
                    trace_metadata=self.trace_metadata,
                )
                if any(
                    self.owner._contains_formula_recipe(
                        value, self.hyp_exps, self.diag_report, self.catalog_operators
                    )
                    for value in (
                        self.reflection.conclusion,
                        self.reflection.evidence_summary,
                    )
                ):
                    self.reflection = None
                elif self.owner._contains_unverified_or_invalid_claims(
                    self.reflection, self.has_passed, len(self.hyp_exps)
                ):
                    self.reflection = None
                    self.unverified_claim_detected = True
            except Exception as exc:
                logger.warning(
                    "Dynamic reflection failed for hypothesis '%s', falling back to heuristic: %s",
                    self.hypothesis.hypothesis_id,
                    exc,
                )
                self.reflection = None

        self.owner.last_reflection = self.reflection

    def _resolve_finding_text(self) -> None:
        """Resolve the conclusion, confidence, evidence summary and tags."""
        if self.reflection is not None:
            self.conclusion = self.reflection.conclusion
            self.confidence = self.reflection.confidence
            self.evidence_summary = self.reflection.evidence_summary
            if not self.evidence_summary:
                self.evidence_summary = (
                    f"Evaluated {len(self.hyp_exps)} experiment(s). "
                    f"Supporting: {len(self.supporting)}, Contradicting: {len(self.contradicting)}. "
                    f"Observed failure modes: {', '.join(self.all_failures) or 'None'}."
                )
            self.tags = (
                list(self.reflection.tags)
                if self.reflection.tags
                else ["synthesized_finding", "dynamic_reflection"]
            )
            self.next_actions = self.owner._fallback_next_actions(self.all_failures)
        else:
            (
                self.conclusion,
                self.confidence,
                self.evidence_summary,
                self.tags,
                self.next_actions,
            ) = self.owner._heuristic_synthesize(
                hyp_exps=self.hyp_exps,
                supporting=self.supporting,
                contradicting=self.contradicting,
                all_failures=self.all_failures,
                max_sharpe=self.max_sharpe,
                best_exp=self.best_exp,
                has_passed=self.has_passed,
                diag_report=self.diag_report,
            )
            if (
                self.unverified_claim_detected
                and "mechanism_unverified" not in self.tags
            ):
                self.tags.append("mechanism_unverified")

    def _derive_directive_and_category(self) -> None:
        """Derive the experiment directive, evidence ids and finding category."""
        self.finding_id_hash = hashlib.sha256(
            f"{self.hypothesis.hypothesis_id}:{len(self.hyp_exps)}:{self.conclusion[:40]}".encode()
        ).hexdigest()[:16]

        self.root_cause_code = (
            self.all_failures[0].upper() if self.all_failures else None
        )
        self.controller = ExperimentController()
        self.directive = self.controller.decide(
            root_cause_code=self.root_cause_code,
            history=self.hyp_exps,
            prior_experiment_ids=[
                experiment.experiment_id for experiment in self.hyp_exps
            ],
            current_expression=self.best_exp.expression if self.best_exp else None,
            metrics=self.best_metrics,
            metrics_complete=bool(
                self.best_exp and self.best_exp.simulation and self.best_exp.evaluation
            ),
            branch_directives=self.next_actions,
        )
        self.evidence_experiment_ids = list(
            dict.fromkeys([*self.supporting, *self.contradicting])
        )

        self.finding_category: str | None = None
        if getattr(self.hypothesis, "category", None):
            self.finding_category = str(self.hypothesis.category)
        elif getattr(self.hypothesis, "target_categories", None):
            self.finding_category = str(self.hypothesis.target_categories[0])
        elif self.hypothesis.tags:
            self.finding_category = str(self.hypothesis.tags[0])


def _is_usable_task_reflection(res: Any) -> bool:
    """Whether a typed reflection task result carries a usable conclusion."""
    return bool(
        isinstance(res, SynthesisReflection)
        or (isinstance(res, dict) and "conclusion" in res)
        or (isinstance(res, str) and res.strip())
        or (
            hasattr(res, "conclusion")
            and isinstance(getattr(res, "conclusion", None), str)
            and getattr(res, "conclusion", "").strip()
        )
    )


def _reflect_via_clients(
    gen: Any, finding_input: Any, reflection_metadata: dict[str, Any]
) -> Any:
    """Run the typed reflection task against the generator's LLM clients."""
    candidates_to_try: list[Any] = []
    inner_client = getattr(gen, "client", None)
    if isinstance(inner_client, LLMClientProtocol):
        candidates_to_try.append(inner_client)
    if callable(getattr(gen, "complete_json", None)):
        candidates_to_try.append(gen)
    if (
        inner_client is not None
        and callable(getattr(inner_client, "complete_json", None))
        and inner_client not in candidates_to_try
    ):
        candidates_to_try.append(inner_client)

    task = FindingReflectionTask()
    for candidate_client in candidates_to_try:
        try:
            res = task.execute(
                candidate_client, finding_input, metadata=reflection_metadata
            )
        except Exception:
            logger.debug(
                "Suppressed exception in _reflect_with_generator()", exc_info=True
            )
            continue
        if _is_usable_task_reflection(res):
            return res
    return None


def _reflect_via_callables(gen: Any, **call_kwargs: Any) -> Any:
    """Fall back to ``gen.reflect``, ``gen.generate`` and ``gen`` itself, in order."""
    for method_name in ("reflect", "generate", None):
        fn = gen if method_name is None else getattr(gen, method_name, None)
        if not callable(fn):
            continue
        try:
            res = fn(**call_kwargs)
        except Exception:
            continue
        if isinstance(res, (SynthesisReflection, dict, str)) or hasattr(
            res, "conclusion"
        ):
            return res
    return None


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
        if re.search(formula_call, text) or re.search(
            function_recipe, text, re.IGNORECASE
        ):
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
        technical_targets = rf"(?:operator|{parameter_terms}|formula|expression|signal|polarity|direction|sign)"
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
        if (
            "THRESHOLD_FAILED" in reasons
            or "LOW_SHARPE" in reasons
            or "LOW_FITNESS" in reasons
        ):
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
            if catalog is not None and hasattr(catalog, "operators"):
                operators = getattr(catalog, "operators", None)
                if isinstance(operators, (list, tuple, set)):
                    return [
                        getattr(op, "name", str(op))
                        for op in operators
                        if isinstance(op, (str, object)) and hasattr(op, "name")
                    ]
        return []

    def _catalogued_fields_for_expression(self, expression: str | None) -> list[str]:
        if not expression or self.generator is None:
            return []
        catalog = getattr(self.generator, "catalog", None)
        if catalog is None or not hasattr(catalog, "field_names"):
            return []
        raw_field_names = getattr(catalog, "field_names", ())
        field_names = (
            raw_field_names() if callable(raw_field_names) else raw_field_names
        )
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
            "one": 1,
            "two": 2,
            "three": 3,
            "four": 4,
            "five": 5,
            "six": 6,
            "seven": 7,
            "eight": 8,
            "nine": 9,
            "ten": 10,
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
                logger.debug(
                    "Suppressed exception in _contains_unverified_or_invalid_claims()",
                    exc_info=True,
                )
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
        return _FindingSynthesis(self).run(
            hypothesis=hypothesis,
            experiments=experiments,
            prior_findings=prior_findings,
            policy=policy,
            trace_metadata=trace_metadata,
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
        reflection_metadata = {
            "hypothesis_id": hypothesis.hypothesis_id,
            "lineage_id": getattr(hypothesis, "lineage_id", None)
            or hypothesis.hypothesis_id,
            "context_snapshot_hash": getattr(hypothesis, "context_snapshot_hash", None),
            "experiment_count": len(experiments),
            **(trace_metadata or {}),
        }
        finding_input = _build_reflection_input(
            hypothesis=hypothesis,
            experiments=experiments,
            peak_metrics=peak_metrics,
            failure_reasons=failure_reasons,
            diag_report=diag_report,
            prior_findings=prior_findings,
            policy=policy,
        )
        raw_response = _reflect_via_clients(gen, finding_input, reflection_metadata)
        if raw_response is None:
            raw_response = _reflect_via_callables(
                gen,
                hypothesis=hypothesis,
                experiments=experiments,
                peak_metrics=peak_metrics,
                failure_reasons=failure_reasons,
                prompt=user_prompt,
            )
        if raw_response is None:
            raise ValueError(f"Unable to extract reflection from generator {type(gen)}")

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
            best_turnover = (
                (best_exp.metrics or {}).get("turnover", 0.0) if best_exp else 0.0
            )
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


def _failed_check_names(checks: Any) -> list[str]:
    """Normalize string/dict platform checks into failed check labels."""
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
    return failed_checks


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

    failed_checks = _failed_check_names(checks)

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
