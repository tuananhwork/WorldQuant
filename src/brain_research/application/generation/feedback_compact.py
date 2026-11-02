"""Feedback compact: _CompactExperimentFeedback."""

from __future__ import annotations

import logging
import math

from brain_research.domain.policy_thresholds import resolve_policy_thresholds

logger = logging.getLogger(__name__)


LOOKBACK_POSITIVE_DIRECTIVE = "Observed temporal lookback or lag constraint failure; review the active catalog signature and research-horizon contract before generating the next candidate."


EVENT_TYPE_BACKFILL_DIRECTIVE = "Observed event-type compatibility failure; review the active catalog field type and downstream operator contract before generating the next candidate."


class _CompactExperimentFeedback:
    """Method-object form of `_format_compact_experiment_feedback`: locals become attributes, phases become methods."""

    def __init__(
        self,
        expr: str,
        sharpe: float,
        turnover: float,
        fitness: float,
        reasons: list[str],
        sim_status: str | None,
        error_code: str | None,
        max_turnover: float,
        min_turnover: float,
        min_sharpe: float,
        min_fitness: float,
        is_positive: bool,
        category: str | None,
        returns: float | None,
        margin: float | None,
        drawdown: float | None,
        long_count: int | float | None,
        short_count: int | float | None,
        concentration: float | None,
        concentration_limit: float | None,
        fields_used: list[str] | None,
    ) -> None:
        self.expr = expr
        self.sharpe = sharpe
        self.turnover = turnover
        self.fitness = fitness
        self.reasons = reasons
        self.sim_status = sim_status
        self.error_code = error_code
        self.max_turnover = max_turnover
        self.min_turnover = min_turnover
        self.min_sharpe = min_sharpe
        self.min_fitness = min_fitness
        self.is_positive = is_positive
        self.category = category
        self.returns = returns
        self.margin = margin
        self.drawdown = drawdown
        self.long_count = long_count
        self.short_count = short_count
        self.concentration = concentration
        self.concentration_limit = concentration_limit
        self.fields_used = fields_used

    def run(self) -> str:
        early = self._summarize_telemetry()
        if early is not None:
            return early

        early = self._format_backend_error()
        if early is not None:
            return early

        early = self._format_turnover_failure()
        if early is not None:
            return early

        early = self._format_risk_failure()
        if early is not None:
            return early

        early = self._format_threshold_failure()
        if early is not None:
            return early

        return (
            f"- [FAILED - Unverified ({self.metrics_summary_str})]: {self.masked_target} -> "
            "Diagnostic: Review catalog-defined syntax, arity, units, and field compatibility."
        )

    def _summarize_telemetry(self) -> str | None:
        """Mask the signal and format the metrics; return the passed-line when positive."""
        if self.fields_used:
            self.masked_target = (
                f"(Prior signal using fields: [{', '.join(self.fields_used[:6])}])"
            )
        else:
            self.topic_desc = f"in {self.category}" if self.category else ""
            self.masked_target = f"(Prior signal {self.topic_desc})".strip()

        # Full-spectrum metrics telemetry formatting
        self.metrics_parts = [
            f"Sharpe: {self.sharpe:.2f}",
            f"Fitness: {self.fitness:.2f}",
        ]
        if self.returns is not None:
            self.metrics_parts.append(f"Return: {self.returns:.2%}")
        if self.margin is not None:
            self.margin_bps = (
                self.margin * 10000 if abs(self.margin) < 0.1 else self.margin
            )
            self.metrics_parts.append(f"Margin: {self.margin_bps:.1f} bps")
        if self.drawdown is not None:
            self.metrics_parts.append(f"MaxDD: {self.drawdown:.1%}")
        if self.long_count is not None and self.short_count is not None:
            self.metrics_parts.append(
                f"Holdings: {int(self.long_count)}L/{int(self.short_count)}S"
            )
        if self.concentration is not None:
            self.conc_str = f"Concentration: {self.concentration:.1%}"
            if self.concentration_limit is not None:
                self.conc_str += f" (Limit: {self.concentration_limit:.1%})"
            self.metrics_parts.append(self.conc_str)
        self.metrics_summary_str = ", ".join(self.metrics_parts)

        if self.is_positive:
            return (
                f"- [PASSED ({self.metrics_summary_str})]: '[Masked Formula]' -> "
                "Diagnostic: Candidate met the active policy requirements."
            )
        return None

    def _format_backend_error(self) -> str | None:
        """Format simulations that failed on the backend without metrics."""
        self.reasons_upper = [r.upper() for r in self.reasons]
        self.reasons_combined = " ".join(self.reasons_upper)

        # Some adapters retain usable metrics while marking the transport/result
        # envelope as failed.  Prefer metric diagnostics whenever at least one
        # metric is present; reserve the syntax/error branch for metric-less
        # failures so policy comparisons are not discarded.
        self.has_metric_signal = any(
            value != 0.0 for value in (self.sharpe, self.turnover, self.fitness)
        )
        if (
            self.sim_status == "FAILED" or self.error_code
        ) and not self.has_metric_signal:
            self.reason = self.error_code or (
                self.reasons[0] if self.reasons else "Simulation error on backend"
            )
            self.reason_str = str(self.reason)
            self.reason_lower = self.reason_str.lower()
            if (
                'attribute "lookback"' in self.reason_str
                or "attribute 'lookback'" in self.reason_str
                or (
                    "lookback" in self.reason_lower
                    and "positive integer" in self.reason_lower
                )
            ):
                return (
                    f"- [FAILED - Lookback Constraint ({self.metrics_summary_str})]: {self.masked_target} -> "
                    f"Diagnostic: {LOOKBACK_POSITIVE_DIRECTIVE}"
                )
            if (
                "does not support event inputs" in self.reason_lower
                or "event inputs" in self.reason_lower
            ):
                return (
                    f"- [FAILED - Event Type Mismatch ({self.metrics_summary_str})]: {self.masked_target} -> "
                    f"Diagnostic: {EVENT_TYPE_BACKFILL_DIRECTIVE}"
                )
            return (
                f"- [FAILED - {self.reason} ({self.metrics_summary_str})]: {self.masked_target} -> "
                "Diagnostic: Review catalog-defined syntax, arity, units, and field compatibility."
            )
        return None

    def _format_turnover_failure(self) -> str | None:
        """Format high or low turnover failures."""
        if (
            self.turnover > self.max_turnover
            or "HIGH_TURNOVER" in self.reasons_combined
            or any(
                "TURNOVER" in r
                for r in self.reasons_upper
                if "HIGH" in r or "THRESHOLD" in r
            )
        ):
            self.to_bound = (
                self.max_turnover
                if math.isinf(self.max_turnover) is False
                else resolve_policy_thresholds().max_turnover
            )
            self.delta = (
                self.turnover - self.to_bound if self.turnover > self.to_bound else 0.0
            )
            self.delta_str = f" by delta +{self.delta:.4f}" if self.delta > 0 else ""
            return (
                f"- [FAILED - High Turnover ({self.turnover:.2f}) (HIGH_TURNOVER, {self.turnover:.2f} > {self.to_bound:.2f}) (Sharpe: {self.sharpe:.2f}, Fitness: {self.fitness:.2f})]: {self.masked_target} -> "
                f"Diagnostic: Turnover exceeded policy limit ({self.to_bound:.2f}){self.delta_str}."
            )

        if (
            (0.0 < self.turnover <= self.min_turnover)
            or "LOW_TURNOVER" in self.reasons_combined
            or (
                "THRESHOLD_FAILED:TURNOVER" in self.reasons_combined
                and self.turnover <= self.min_turnover
            )
        ):
            return (
                f"- [FAILED - Low Turnover ({self.turnover:.2f})]: {self.masked_target} -> "
                "Diagnostic: Observed turnover is below the active lower bound."
            )
        return None

    def _format_risk_failure(self) -> str | None:
        """Format sub-universe, concentration, divisor and negative-drift failures."""
        if "SUB_UNIVERSE" in self.reasons_combined:
            return (
                f"- [FAILED - Sub-Universe Sharpe ({self.metrics_summary_str})]: {self.masked_target} -> "
                "Diagnostic: Sharpe among the most liquid, largest names (the platform's "
                "sub-universe) is below the required share of the full-universe Sharpe; the "
                "edge comes mainly from the less liquid names. This does not identify a causal field."
            )

        if "CONCENTRATED_WEIGHT" in self.reasons_combined:
            return (
                f"- [FAILED - Concentrated Weight ({self.metrics_summary_str})]: {self.masked_target} -> "
                "Diagnostic: Signal failed CONCENTRATED_WEIGHT limits. "
                "Field sparsity is unverified, so no cause is established."
            )

        if "UNCONSTRAINED_DIVIDE" in self.reasons_combined:
            return (
                f"- [FAILED - Unconstrained Divisor ({self.metrics_summary_str})]: {self.masked_target} -> "
                "Diagnostic: Ratio division operation contains raw unbounded divisor; ensure denominator is mathematically bounded against extreme leverage."
            )

        if self.sharpe <= -0.50:
            return (
                f"- [FAILED - Severe Negative Return Drift (Sharpe: {self.sharpe:.2f})]: {self.masked_target} -> "
                "Diagnostic: The signal generated persistent inverse cross-sectional returns with significant negative drift."
            )
        return None

    def _format_threshold_failure(self) -> str | None:
        """Format Sharpe, fitness and first-reason failures."""
        if self.sharpe < self.min_sharpe or "LOW_SHARPE" in self.reasons_combined:
            self.telemetry_suffix = (
                f" ({self.metrics_summary_str})" if self.returns is not None else ""
            )
            return (
                f"- [FAILED - Low Sharpe ({self.sharpe:.2f})]{self.telemetry_suffix}: {self.masked_target} -> "
                "Diagnostic: Observed Sharpe is below the active policy requirement."
            )

        if self.fitness < self.min_fitness or "LOW_FITNESS" in self.reasons_combined:
            return (
                f"- [FAILED - Low Fitness ({self.metrics_summary_str})]: {self.masked_target} -> "
                "Diagnostic: Observed fitness is below the active policy threshold."
            )

        if self.reasons:
            self.reason = self.reasons[0]
            return (
                f"- [FAILED - {self.reason} ({self.metrics_summary_str})]: {self.masked_target} -> "
                "Diagnostic: Review catalog-defined syntax, arity, units, and field compatibility."
            )
        return None
