"""Dynamic diagnostic reflection engine for WorldQuant BRAIN simulation failures.

Provides unbiased quantitative failure diagnosis, operator family recommendations,
and zero-template prompt context compilation across the 5 core WQB simulation error categories.
"""

from __future__ import annotations

from typing import Any

from brain_research.config import load_settings
from brain_research.domain.models_execution import (
    DiagnosticCategory,
    DiagnosticCue,
    DiagnosticFeedback,
    DiagnosticSeverity,
)
from brain_research.domain.policy_thresholds import resolve_policy_thresholds

# WQ Fitness uses max(turnover, 0.125): below this floor lower turnover earns nothing.
FITNESS_TURNOVER_FLOOR = 0.125


def _safe_float(val: Any) -> float | None:
    """Safely convert value to float, returning None on failure."""
    if val is None:
        return None
    try:
        return float(val)
    except ValueError, TypeError:
        return None


def _extract_metric(scorecard: dict[str, Any], *candidate_keys: str) -> float | None:
    """Extract first matching metric from scorecard case-insensitively."""
    lower_map = {k.lower().replace("_", ""): v for k, v in scorecard.items()}
    for key in candidate_keys:
        norm = key.lower().replace("_", "")
        if norm in lower_map:
            val = _safe_float(lower_map[norm])
            if val is not None:
                return val
    return None


def _is_check_failed(check: dict[str, Any], target_name: str) -> bool:
    """Check if a check dict corresponds to target_name and failed."""
    name = str(check.get("name", "")).upper()
    target = target_name.upper()
    if name != target and target not in name:
        return False
    result = check.get("result")
    if isinstance(result, str) and result.upper() in ("FAIL", "FAILED", "ERROR"):
        return True
    if result is False:
        return True
    if check.get("passed") is False:
        return True
    return False


class _SimulationDiagnostics:
    """Method-object form of `build_simulation_diagnostics`: locals become attributes, phases become methods."""

    def __init__(
        self,
        checks: list[dict[str, Any]],
        scorecard: dict[str, float],
        expression: str | None,
        policy: Any | None,
    ) -> None:
        self.checks = checks
        self.scorecard = scorecard
        self.expression = expression
        self.policy = policy

    def run(self) -> list[DiagnosticFeedback]:
        self._resolve_thresholds()

        # -------------------------------------------------------------------------
        # 1. CONCENTRATED_WEIGHT
        # -------------------------------------------------------------------------
        self._diagnose_concentration()

        # -------------------------------------------------------------------------
        # 2. LOW_SUB_UNIVERSE_SHARPE
        # -------------------------------------------------------------------------
        self._diagnose_sub_universe()

        # -------------------------------------------------------------------------
        # 3. TURNOVER (HIGH_TURNOVER / LOW_TURNOVER)
        # -------------------------------------------------------------------------
        self._diagnose_turnover()

        # -------------------------------------------------------------------------
        # 4. LOW_SHARPE
        # -------------------------------------------------------------------------
        self._diagnose_sharpe()

        # -------------------------------------------------------------------------
        # 5. LOW_FITNESS & NEAR_MISS_FITNESS_TURNOVER_CHURN
        # -------------------------------------------------------------------------
        self._diagnose_fitness()

        return self.diagnostics

    def _resolve_thresholds(self) -> None:
        """Resolve policy thresholds with settings fallbacks."""
        self.settings = load_settings()

        self.thresholds = resolve_policy_thresholds(self.policy, self.settings)
        self.max_to = self.thresholds.max_turnover
        self.min_to = self.thresholds.min_turnover
        self.min_sh = self.thresholds.min_sharpe
        self.min_fit = self.thresholds.min_fitness

        self.raw_max_conc = getattr(self.policy, "max_concentration", None)
        self.max_conc = (
            float(self.raw_max_conc)
            if self.raw_max_conc is not None
            else float(self.settings.evaluation_max_concentration)
        )

        self.raw_sub_sh = getattr(
            self.policy, "min_sub_universe_sharpe", None
        ) or getattr(self.policy, "sub_universe_sharpe", None)
        self.sub_sh_thresh = (
            float(self.raw_sub_sh)
            if self.raw_sub_sh is not None
            else float(self.settings.evaluation_screening_sub_universe_sharpe or 0.37)
        )

        self.raw_min_pos = getattr(self.policy, "min_stock_count", None) or getattr(
            self.policy, "min_positions", None
        )
        self.min_positions = (
            float(self.raw_min_pos)
            if self.raw_min_pos is not None
            else float(self.settings.evaluation_min_stock_count)
        )

        self.diagnostics: list[DiagnosticFeedback] = []

    def _diagnose_concentration(self) -> None:
        """Report concentrated-weight and position-count observations."""
        self.cw_check_failed = any(
            _is_check_failed(c, "CONCENTRATED_WEIGHT") for c in self.checks
        )
        self.weight_val = _extract_metric(
            self.scorecard, "weight", "max_weight", "maxWeight", "concentrated_weight"
        )
        # The platform check carries the breaching day and that day's maximum weight.
        self.cw_date: str | None = None
        self.cw_limit: float | None = None
        for chk in self.checks:
            if not _is_check_failed(chk, "CONCENTRATED_WEIGHT"):
                continue
            if isinstance(chk.get("value"), (int, float)):
                self.weight_val = float(chk["value"])
            if isinstance(chk.get("limit"), (int, float)):
                self.cw_limit = float(chk["limit"])
            if chk.get("date"):
                self.cw_date = str(chk["date"])
        self.long_count = _extract_metric(self.scorecard, "longCount", "long_count")
        self.short_count = _extract_metric(self.scorecard, "shortCount", "short_count")

        self.is_cw = (
            self.cw_check_failed
            or (self.weight_val is not None and self.weight_val > self.max_conc)
            or (self.long_count is not None and self.long_count < self.min_positions)
            or (self.short_count is not None and self.short_count < self.min_positions)
        )

        if self.is_cw:
            self.cues: list[DiagnosticCue] = []
            if self.weight_val is not None and self.weight_val > self.max_conc:
                self.cues.append(
                    DiagnosticCue(
                        metric_name="max_weight",
                        observed_value=self.weight_val,
                        threshold_value=self.max_conc,
                        message=(
                            f"One instrument carried {self.weight_val:.1%} of the weight"
                            + (f" on {self.cw_date}" if self.cw_date else "")
                            + f" (limit {self.cw_limit if self.cw_limit is not None else self.max_conc:.0%}). "
                            "Weight concentrates on days when few instruments hold weight, "
                            "such as days where the inputs have little coverage."
                        ),
                    )
                )
            if self.long_count is not None and self.long_count < self.min_positions:
                self.cues.append(
                    DiagnosticCue(
                        metric_name="long_count",
                        observed_value=self.long_count,
                        threshold_value=self.min_positions,
                        message=f"Long position count fell below minimum universe diversification threshold ({int(self.min_positions)} stocks).",
                    )
                )
            if self.short_count is not None and self.short_count < self.min_positions:
                self.cues.append(
                    DiagnosticCue(
                        metric_name="short_count",
                        observed_value=self.short_count,
                        threshold_value=self.min_positions,
                        message=f"Short position count fell below minimum universe diversification threshold ({int(self.min_positions)} stocks).",
                    )
                )
            if not self.cues and self.cw_check_failed:
                self.cues.append(
                    DiagnosticCue(
                        metric_name="concentrated_weight_check",
                        observed_value=None,
                        threshold_value=self.max_conc,
                        message=(
                            "WorldQuant simulation check 'CONCENTRATED_WEIGHT' failed. It "
                            "fails when one instrument carries too much weight or when too "
                            "few instruments hold weight on a significant number of days."
                        ),
                    )
                )

            self.evidence: dict[str, Any] = {}
            if self.weight_val is not None:
                self.evidence["max_weight"] = self.weight_val
            if self.long_count is not None:
                self.evidence["longCount"] = self.long_count
            if self.short_count is not None:
                self.evidence["shortCount"] = self.short_count
            if self.expression:
                self.evidence["expression"] = self.expression

            self.diagnostics.append(
                DiagnosticFeedback(
                    category=DiagnosticCategory.CONCENTRATED_WEIGHT,
                    severity=DiagnosticSeverity.FATAL,
                    title="Concentrated Weight / Low Diversification",
                    summary="Portfolio weight concentration limits violated or stock counts fell below diversification threshold.",
                    cues=self.cues,
                    quantitative_evidence=self.evidence,
                )
            )

    def _diagnose_sub_universe(self) -> None:
        """Report low sub-universe Sharpe observations."""
        self.sub_sharpe_check_failed = any(
            _is_check_failed(c, "SUB_UNIVERSE_SHARPE")
            or _is_check_failed(c, "LOW_SUB_UNIVERSE_SHARPE")
            for c in self.checks
        )
        self.sub_sharpe = _extract_metric(
            self.scorecard, "sub_universe_sharpe", "subUniverseSharpe", "sub_sharpe"
        )
        # The platform check carries the authoritative value and its universe-scaled limit.
        for chk in self.checks:
            if not _is_check_failed(chk, "SUB_UNIVERSE_SHARPE"):
                continue
            if isinstance(chk.get("value"), (int, float)):
                self.sub_sharpe = float(chk["value"])
            if isinstance(chk.get("limit"), (int, float)):
                self.sub_sh_thresh = float(chk["limit"])

        self.alpha_sharpe = _extract_metric(self.scorecard, "sharpe", "is_sharpe")
        self.is_low_sub_sharpe = self.sub_sharpe_check_failed or (
            self.sub_sharpe is not None and self.sub_sharpe < self.sub_sh_thresh
        )

        if self.is_low_sub_sharpe:
            self.cues = []
            if self.sub_sharpe is not None:
                self.cues.append(
                    DiagnosticCue(
                        metric_name="sub_universe_sharpe",
                        observed_value=self.sub_sharpe,
                        threshold_value=self.sub_sh_thresh,
                        message=(
                            f"Sub-universe Sharpe {self.sub_sharpe:.2f} is below its limit "
                            f"{self.sub_sh_thresh:.2f}."
                            + (
                                f" The limit scales with the alpha's own Sharpe "
                                f"({self.alpha_sharpe:.2f}): Sharpe earned in illiquid "
                                "names raises it without helping the more liquid "
                                "sub-universe."
                                if self.alpha_sharpe is not None
                                else ""
                            )
                        ),
                    )
                )
            else:
                self.cues.append(
                    DiagnosticCue(
                        metric_name="sub_universe_sharpe_check",
                        observed_value=None,
                        threshold_value=self.sub_sh_thresh,
                        message="WorldQuant simulation check 'SUB_UNIVERSE_SHARPE' failed.",
                    )
                )

            self.evidence = {}
            if self.sub_sharpe is not None:
                self.evidence["sub_universe_sharpe"] = self.sub_sharpe

            self.diagnostics.append(
                DiagnosticFeedback(
                    category=DiagnosticCategory.LOW_SUB_UNIVERSE_SHARPE,
                    severity=DiagnosticSeverity.CRITICAL,
                    title="Low Sub-Universe Sharpe Ratio",
                    summary="Alpha performance degrades severely on liquid large-cap sub-universes.",
                    cues=self.cues,
                    quantitative_evidence=self.evidence,
                )
            )

    def _diagnose_turnover(self) -> None:
        """Report high or low turnover observations."""
        self.turnover = _extract_metric(self.scorecard, "turnover")
        self.turnover_check_failed = any(
            _is_check_failed(c, "TURNOVER") for c in self.checks
        )
        self.high_turnover_check = any(
            _is_check_failed(c, "HIGH_TURNOVER") for c in self.checks
        )
        self.low_turnover_check = any(
            _is_check_failed(c, "LOW_TURNOVER") for c in self.checks
        )

        self.is_high_turnover = self.high_turnover_check or (
            self.turnover is not None and self.turnover > self.max_to
        )
        self.is_low_turnover = self.low_turnover_check or (
            self.turnover is not None and self.turnover < self.min_to
        )

        if self.turnover_check_failed and not (
            self.is_high_turnover or self.is_low_turnover
        ):
            if self.turnover is not None:
                if self.turnover > self.max_to:
                    self.is_high_turnover = True
                elif self.turnover < self.min_to:
                    self.is_low_turnover = True
                else:
                    self.is_high_turnover = (
                        True  # default to high turnover when ambiguous
                    )
            else:
                self.is_high_turnover = True

        if self.is_high_turnover:
            self.cues = [
                DiagnosticCue(
                    metric_name="turnover",
                    observed_value=self.turnover,
                    threshold_value=self.max_to,
                    message=f"Daily portfolio turnover exceeds the upper limit of {self.max_to:.2f}.",
                )
            ]
            self.evidence = (
                {"turnover": self.turnover} if self.turnover is not None else {}
            )
            self.diagnostics.append(
                DiagnosticFeedback(
                    category=DiagnosticCategory.HIGH_TURNOVER,
                    severity=DiagnosticSeverity.CRITICAL,
                    title="Excessive Portfolio Turnover",
                    summary=f"Turnover exceeds maximum allowable threshold ({self.max_to:.2f}), indicating excessive portfolio churn.",
                    cues=self.cues,
                    quantitative_evidence=self.evidence,
                )
            )
        elif self.is_low_turnover:
            self.cues = [
                DiagnosticCue(
                    metric_name="turnover",
                    observed_value=self.turnover,
                    threshold_value=self.min_to,
                    message=f"Daily portfolio turnover is below the minimum threshold of {self.min_to:.2f}.",
                )
            ]
            self.evidence = (
                {"turnover": self.turnover} if self.turnover is not None else {}
            )
            self.diagnostics.append(
                DiagnosticFeedback(
                    category=DiagnosticCategory.LOW_TURNOVER,
                    severity=DiagnosticSeverity.CRITICAL,
                    title="Insufficient Portfolio Turnover",
                    summary=f"Turnover falls below minimum threshold ({self.min_to:.2f}), indicating frozen or excessively static allocations.",
                    cues=self.cues,
                    quantitative_evidence=self.evidence,
                )
            )

    def _diagnose_sharpe(self) -> None:
        """Report Sharpe below the policy threshold."""
        self.sharpe = _extract_metric(self.scorecard, "sharpe", "is_sharpe")
        if self.sharpe is not None and self.sharpe < self.min_sh:
            self.cues = [
                DiagnosticCue(
                    metric_name="sharpe",
                    observed_value=self.sharpe,
                    threshold_value=self.min_sh,
                    message=f"Annualized in-sample Sharpe ratio is below the required hurdle rate of {self.min_sh:.2f}.",
                )
            ]
            self.diagnostics.append(
                DiagnosticFeedback(
                    category=DiagnosticCategory.LOW_SHARPE,
                    severity=DiagnosticSeverity.CRITICAL,
                    title="Low In-Sample Sharpe Ratio",
                    summary=f"In-sample Sharpe ratio fails to achieve the minimum hurdle rate ({self.min_sh:.2f}).",
                    cues=self.cues,
                    quantitative_evidence={"sharpe": self.sharpe},
                )
            )

    def _resolve_fitness_threshold(self) -> None:
        """Resolve the effective minimum fitness, honouring the platform check limit."""
        self.fitness_check = next(
            (
                c
                for c in self.checks
                if _is_check_failed(c, "LOW_FITNESS") or _is_check_failed(c, "FITNESS")
            ),
            None,
        )
        self.effective_min_fit = self.min_fit
        if self.fitness_check is not None:
            self.check_limit = _safe_float(
                self.fitness_check.get("limit") or self.fitness_check.get("threshold")
            )
            if (
                self.check_limit is not None
                and self.check_limit > self.effective_min_fit
            ):
                self.effective_min_fit = self.check_limit

        self.has_fitness_rejection = self.fitness_check is not None

    def _classify_near_miss(self) -> None:
        """Decide whether the fitness gap is a near miss given Sharpe and turnover."""
        self.margin = _extract_metric(self.scorecard, "margin")
        self.effective_margin = self.margin if self.margin is not None else 0.0
        self.is_near_miss = bool(
            self.sharpe is not None
            and self.sharpe >= self.min_sh
            and self.fitness is not None
            and self.settings.near_miss_fitness_min
            <= self.fitness
            <= self.settings.near_miss_fitness_max
            and self.turnover is not None
            and (
                self.turnover > self.settings.churn_turnover_extreme
                or (
                    self.turnover > self.settings.churn_turnover_tier3_threshold
                    and (
                        self.sharpe < self.settings.churn_tier3_min_sharpe
                        or self.effective_margin < self.settings.margin_tier3_min
                    )
                )
                or (
                    self.settings.churn_turnover_tier2_threshold
                    < self.turnover
                    <= self.settings.churn_turnover_tier3_threshold
                    and self.effective_margin < self.settings.margin_tier2_min
                )
                or (
                    self.settings.churn_turnover_tier1_threshold
                    < self.turnover
                    <= self.settings.churn_turnover_tier2_threshold
                    and self.effective_margin < self.settings.margin_tier_floor
                )
            )
        )

    def _fitness_binding(self) -> dict[str, Any]:
        """[POLICY:FITNESS_BINDING] Which term of Fitness binds, with the level it needs.

        Fitness = Sharpe * sqrt(|returns| / max(turnover, 0.125)): at or below the
        turnover floor only returns can raise it; above it, turnover can.
        """
        returns = _extract_metric(self.scorecard, "returns")
        if not self.sharpe or self.turnover is None or returns is None:
            return {}
        ratio = (self.effective_min_fit / abs(self.sharpe)) ** 2
        if self.turnover <= FITNESS_TURNOVER_FLOOR:
            return {
                "binding_constraint": "RETURNS",
                "returns": returns,
                "required_returns": FITNESS_TURNOVER_FLOOR * ratio,
            }
        return {
            "binding_constraint": "TURNOVER",
            "returns": returns,
            "max_turnover_for_target": abs(returns) / ratio,
        }

    def _diagnose_fitness(self) -> None:
        """Report fitness shortfalls and near-miss observations."""
        self._resolve_fitness_threshold()
        self.fitness = _extract_metric(self.scorecard, "fitness")
        if self.fitness is not None and (
            self.fitness < self.effective_min_fit or self.has_fitness_rejection
        ):
            self._classify_near_miss()
            self.binding = self._fitness_binding()
            if self.binding.get("binding_constraint") == "RETURNS":
                self.is_near_miss = False

            if self.is_near_miss:
                self.turnover_thresh = (
                    0.30
                    if (self.margin is not None and self.margin >= 0.0006)
                    else 0.10
                )
                self.margin_str = (
                    f"{self.margin * 10000:.1f} bps"
                    if self.margin is not None
                    else "N/A"
                )
                self.cues = [
                    DiagnosticCue(
                        metric_name="fitness",
                        observed_value=self.fitness,
                        threshold_value=self.effective_min_fit,
                        message=(
                            f"Fitness is in near-miss range ({self.fitness:.2f} in "
                            f"[{self.settings.near_miss_fitness_min:.2f}, "
                            f"{self.settings.near_miss_fitness_max:.2f}]) due to elevated "
                            f"turnover churn ({self.turnover:.2%}) relative to trade margin "
                            f"({self.margin_str})."
                        ),
                    ),
                    DiagnosticCue(
                        metric_name="turnover",
                        observed_value=self.turnover,
                        threshold_value=self.turnover_thresh,
                        message=f"Daily turnover ({self.turnover:.2%}) with margin {self.margin_str} erodes Fitness below the {self.effective_min_fit:.2f} hurdle.",
                    ),
                    DiagnosticCue(
                        metric_name="sharpe",
                        observed_value=self.sharpe,
                        threshold_value=self.min_sh,
                        message=f"In-sample Sharpe ({self.sharpe:.2f}) meets hurdle rate ({self.min_sh:.2f}), confirming strong underlying predictive signal.",
                    ),
                ]
                self.evidence = {
                    "fitness": self.fitness,
                    "sharpe": self.sharpe,
                    "turnover": self.turnover,
                    "fault_culprit": "NEAR_MISS_FITNESS_TURNOVER_CHURN",
                    "actionable_prescription": "Observed turnover is eroding fitness relative to trade margin.",
                    **self.binding,
                }
                self.diagnostics.append(
                    DiagnosticFeedback(
                        category=DiagnosticCategory.NEAR_MISS_FITNESS_TURNOVER_CHURN,
                        severity=DiagnosticSeverity.CRITICAL,
                        title="Near-Miss Fitness Bottleneck (Turnover Churn)",
                        summary=f"Near-miss fitness bottleneck: High Sharpe ({self.sharpe:.2f} >= {self.min_sh:.2f}) but misses Fitness ({self.fitness:.2f} < {self.effective_min_fit:.2f}) due to elevated turnover ({self.turnover:.2%}). Calibrate temporal persistence to suppress churn and elevate return-to-turnover ratio.",
                        cues=self.cues,
                        quantitative_evidence=self.evidence,
                    )
                )
            else:
                self.cues = [
                    DiagnosticCue(
                        metric_name="fitness",
                        observed_value=self.fitness,
                        threshold_value=self.effective_min_fit,
                        message=f"Fitness is below {self.effective_min_fit:.2f}, indicating poor return per unit of portfolio turnover.",
                    )
                ]
                self.diagnostics.append(
                    DiagnosticFeedback(
                        category=DiagnosticCategory.LOW_FITNESS,
                        severity=DiagnosticSeverity.CRITICAL,
                        title="Low Simulation Fitness",
                        summary=self._low_fitness_summary(),
                        cues=self.cues,
                        quantitative_evidence={"fitness": self.fitness, **self.binding},
                    )
                )

    def _low_fitness_summary(self) -> str:
        """State the binding Fitness term with observed versus required levels."""
        target = self.effective_min_fit
        if self.binding.get("binding_constraint") == "RETURNS":
            return (
                f"Fitness is below {target:.2f} because annualized returns "
                f"({self.binding['returns']:.2%}) are too low for this Sharpe: about "
                f"{self.binding['required_returns']:.2%} is needed. Turnover "
                f"({self.turnover:.2%}) is already at or below the "
                f"{FITNESS_TURNOVER_FLOOR:.1%} floor where Fitness stops rewarding lower "
                "turnover, so further smoothing cannot raise Fitness."
            )
        if self.binding.get("binding_constraint") == "TURNOVER":
            return (
                f"Fitness is below {target:.2f} because turnover ({self.turnover:.2%}) "
                f"is high for the returns earned ({self.binding['returns']:.2%}); "
                f"turnover near {self.binding['max_turnover_for_target']:.2%} would "
                "reach the target at this Sharpe."
            )
        return f"Fitness score is below {target:.2f} relative to returns and turnover."


def build_simulation_diagnostics(
    checks: list[dict[str, Any]],
    scorecard: dict[str, float],
    expression: str | None = None,
    policy: Any | None = None,
) -> list[DiagnosticFeedback]:
    """Analyze simulation checks and scorecard to identify quantitative failure modes.

    Covers 5 core WQB simulation error categories:
      1. CONCENTRATED_WEIGHT
      2. LOW_SUB_UNIVERSE_SHARPE
      3. HIGH_TURNOVER / LOW_TURNOVER
      4. LOW_SHARPE
      5. LOW_FITNESS

    Returns prioritized DiagnosticFeedback objects holding observed values versus policy
    thresholds. They never prescribe operators, families, or structures.
    """
    return _SimulationDiagnostics(
        checks=checks, scorecard=scorecard, expression=expression, policy=policy
    ).run()
