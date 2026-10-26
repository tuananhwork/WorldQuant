"""Analysis diagnostics helpers split from analysis."""

from __future__ import annotations

import logging
import re
from typing import Any

from brain_research.application.planner import detect_stagnation as detect_stagnation
from brain_research.domain.evaluation import (
    ComponentAttribution,
    DiagnosticReport,
    SubperiodPerformance,
)
from brain_research.domain.models import (
    Experiment,
)
from brain_research.domain.policy_thresholds import resolve_policy_thresholds
from brain_research.domain.transformations import (
    classify_component_role,
    decompose_signal_components,
    extract_denominator_components,
    has_division_operator,
)
from brain_research.llm_contracts.synthesis import (
    SynthesisReflection as SynthesisReflection,
)

logger = logging.getLogger(__name__)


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
            from brain_research.domain.catalog_inference import infer_field_frequency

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
