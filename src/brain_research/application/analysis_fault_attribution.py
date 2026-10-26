"""Analysis fault attribution helpers split from analysis_diagnostics."""

from __future__ import annotations

import logging
import re
from typing import TYPE_CHECKING

from brain_research.application.planner import detect_stagnation as detect_stagnation
from brain_research.domain.evaluation import (
    ComponentAttribution,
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

if TYPE_CHECKING:
    from brain_research.application.analysis_diagnostics import AlphaDiagnosticEngine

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
