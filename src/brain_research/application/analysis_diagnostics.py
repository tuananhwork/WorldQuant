"""Analysis diagnostics: _SubperiodStability, AlphaDiagnosticEngine."""

from __future__ import annotations

import logging
import re
from typing import Any

from brain_research.application.analysis_fault_attribution import (
    _FaultAttribution,
)
from brain_research.application.planner import detect_stagnation as detect_stagnation
from brain_research.domain.evaluation import (
    ComponentAttribution,
    DiagnosticReport,
    SubperiodPerformance,
)
from brain_research.domain.models import (
    Experiment,
)
from brain_research.llm_contracts.synthesis import (
    SynthesisReflection as SynthesisReflection,
)

logger = logging.getLogger(__name__)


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
