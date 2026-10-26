"""Experiment analysis and structured research finding synthesis.

Transforms raw simulation and evaluation metrics into interpretable quantitative
evidence, failure classifications, and persistent ResearchFinding objects.
"""

from __future__ import annotations

import logging
from typing import Any

from pydantic import Field

from brain_research.application.analysis_diagnostics import (
    AlphaDiagnosticEngine,
)
from brain_research.application.planner import detect_stagnation as detect_stagnation
from brain_research.domain.evaluation import (
    DiagnosticReport,
)
from brain_research.domain.models import Experiment
from brain_research.domain.models_core import StrictModel
from brain_research.domain.models_execution import SubUniverseRiskSummary
from brain_research.domain.models_research import ResearchHypothesis
from brain_research.domain.policy_thresholds import resolve_policy_thresholds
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
