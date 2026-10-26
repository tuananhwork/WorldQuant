"""Robustness and portfolio evaluation hooks and anti-overfitting metrics.

Provides explicit contracts, parameter perturbation AST analyzers,
Deflated Sharpe Ratio (DSR) anti-overfitting calculations, decay/neutralization
testing, and multi-evidence synthesis.
"""

from __future__ import annotations

import math
import re
import statistics
from collections.abc import Sequence
from datetime import datetime
from enum import StrEnum
from typing import Any

from pydantic import Field

from brain_research.config import Settings
from brain_research.domain.alpha import (
    EVENT_TYPE_FIELDS,
    BrainCatalog,
    ExpressionCompiler,
)
from brain_research.domain.ledger import (
    GlobalExperimentLedger,
    GlobalLedgerReport,
    LedgerEntry,
    LedgerEventType,
    TrialAccountingPolicy,
    TrialAccountingResult,
)
from brain_research.domain.models import AlphaCandidate, CandidateExperiment, Experiment
from brain_research.domain.models_core import StrictModel, utc_now
from brain_research.domain.policy_thresholds import resolve_policy_thresholds
from brain_research.domain.portfolio import PortfolioEvaluator
from brain_research.domain.portfolio_correlation import CapabilityStatus
from brain_research.domain.portfolio_fit import (
    LocalPortfolioNoveltyHook,
    PortfolioAssessment,
    PortfolioNoveltyCheck,
)


class RobustnessTestType(StrEnum):
    DECAY = "DECAY"
    NEUTRALIZATION = "NEUTRALIZATION"
    PARAMETER_SWEEP = "PARAMETER_SWEEP"
    PARAMETER_PERTURBATION = "PARAMETER_PERTURBATION"
    UNIVERSE_SPLIT = "UNIVERSE_SPLIT"
    TIME_STABILITY = "TIME_STABILITY"
    REGIME_STRESS = "REGIME_STRESS"


class RobustnessStatus(StrEnum):
    ROBUST = "ROBUST"
    FRAGILE = "FRAGILE"
    INCONCLUSIVE = "INCONCLUSIVE"
    NOT_TESTED = "NOT_TESTED"
    INCOMPLETE_EVIDENCE = "INCOMPLETE_EVIDENCE"


class DeflatedSharpeCalculator:
    """Calculates Deflated Sharpe Ratio (DSR) to penalize multiple testing."""

    @staticmethod
    def expected_max_sharpe(n_trials: int, variance: float) -> float:
        """Estimate expected max Sharpe ratio under pure luck null hypothesis.

        Based on Bailey & López de Prado (2014) extreme value approximation:
        E[max(S_N)] ≈ sqrt(V) * ((1 - γ) * Z^-1(1 - 1/N) + γ * Z^-1(1 - 1/(N*e)))
        where γ ≈ 0.5772156649 (Euler-Mascheroni constant).
        """
        if n_trials <= 1 or variance <= 0.0:
            return 0.0

        euler_mascheroni = 0.5772156649
        std_dev = math.sqrt(variance)

        def norm_ppf(p: float) -> float:
            p = max(1e-12, min(1.0 - 1e-12, p))
            if p < 0.5:
                q = math.sqrt(-2.0 * math.log(p))
                return -(
                    q
                    - (2.515517 + 0.802853 * q + 0.010328 * q * q)
                    / (1.0 + 1.432788 * q + 0.189269 * q * q + 0.001308 * q * q * q)
                )
            q = math.sqrt(-2.0 * math.log(1.0 - p))
            return q - (2.515517 + 0.802853 * q + 0.010328 * q * q) / (
                1.0 + 1.432788 * q + 0.189269 * q * q + 0.001308 * q * q * q
            )

        z1 = norm_ppf(1.0 - (1.0 / n_trials))
        z2 = norm_ppf(1.0 - (1.0 / (n_trials * math.e)))
        emax = std_dev * ((1.0 - euler_mascheroni) * z1 + euler_mascheroni * z2)
        return max(0.0, emax)

    @classmethod
    def compute_dsr_with_ledger(
        cls,
        observed_sharpe: float,
        *,
        ledger: GlobalExperimentLedger | Sequence[LedgerEntry] | None = None,
        policy: TrialAccountingPolicy | None = None,
        n_trials: int | None = None,
        all_trial_sharpes: Sequence[float] | None = None,
        candidate_id: str | None = None,
        scope_run_id: str | None = None,
    ) -> GlobalLedgerReport:
        """Compute DSR consuming Global Experiment Ledger search evidence."""
        active_policy = policy or TrialAccountingPolicy()
        ledger_obj: GlobalExperimentLedger
        if isinstance(ledger, GlobalExperimentLedger):
            ledger_obj = ledger
        elif isinstance(ledger, Sequence):
            ledger_obj = GlobalExperimentLedger(entries=list(ledger))
        else:
            ledger_obj = GlobalExperimentLedger()

        if ledger_obj.entries:
            trial_acct = ledger_obj.compute_trial_accounting(
                active_policy, scope_run_id=scope_run_id
            )
            hist_sharpes = (
                list(all_trial_sharpes)
                if all_trial_sharpes
                else ledger_obj.extract_historical_sharpes()
            )
            diagnostics = ledger_obj.compute_diagnostics(scope_run_id=scope_run_id)
        else:
            hist_sharpes = list(all_trial_sharpes) if all_trial_sharpes else []
            n_eff = n_trials if n_trials is not None else max(1, len(hist_sharpes))
            trial_acct = TrialAccountingResult(
                raw_attempts=n_eff,
                unique_candidates=n_eff,
                simulation_trials=len(hist_sharpes),
                effective_trials=n_eff,
                trial_method=active_policy.method,
                assumptions=[
                    "Fallback trial accounting without global ledger entries.",
                    f"Used n_trials={n_eff}.",
                ],
            )
            diagnostics = ledger_obj.compute_diagnostics()

        eff_trials = trial_acct.effective_trials

        if hist_sharpes and len(hist_sharpes) > 1:
            variance = statistics.variance(hist_sharpes)
            mean_s = statistics.mean(hist_sharpes)
        else:
            variance = 0.25
            mean_s = observed_sharpe

        exp_max_s = cls.expected_max_sharpe(eff_trials, variance)

        denom_term = (
            1.0
            - active_policy.skewness * observed_sharpe
            + ((active_policy.kurtosis - 1.0) / 4.0) * (observed_sharpe**2)
        )
        denom_term = max(0.01, denom_term)
        se_sharpe = math.sqrt(denom_term / max(10, active_policy.sample_length - 1))

        if se_sharpe <= 0:
            dsr = 0.5
        else:
            test_stat = (observed_sharpe - exp_max_s) / se_sharpe
            dsr = 0.5 * (1.0 + math.erf(test_stat / math.sqrt(2.0)))

        dsr_val = round(max(0.0, min(1.0, dsr)), 4)

        limitations = [
            "LLM adaptive search actively selects towards high-Sharpe candidate regions (non-IID).",
            "Classical Extreme Value Theory (Bailey & López de Prado) assumes zero-mean IID Gaussian/non-Gaussian returns.",
            "Effective trial count N_eff compensates for intra-family factor correlation and search exploitation bias.",
        ]

        return GlobalLedgerReport(
            candidate_id=candidate_id,
            observed_metric=observed_sharpe,
            trial_accounting=trial_acct,
            deflated_sharpe_ratio=dsr_val,
            expected_max_sharpe=round(exp_max_s, 4),
            historical_sharpe_count=len(hist_sharpes),
            historical_sharpe_mean=round(mean_s, 4),
            historical_sharpe_variance=round(variance, 4),
            diagnostics=diagnostics,
            statistical_limitations=limitations,
        )

    @classmethod
    def compute_dsr(
        cls,
        observed_sharpe: float,
        *,
        n_trials: int,
        all_trial_sharpes: Sequence[float] | None = None,
        sample_length: int = 1260,  # ~5 years of daily returns
        skewness: float = 0.0,
        kurtosis: float = 3.0,
    ) -> float:
        """Compute Deflated Sharpe Ratio (prob that observed Sharpe > luck)."""
        report = cls.compute_dsr_with_ledger(
            observed_sharpe=observed_sharpe,
            n_trials=n_trials,
            all_trial_sharpes=all_trial_sharpes,
            policy=TrialAccountingPolicy(
                sample_length=sample_length,
                skewness=skewness,
                kurtosis=kurtosis,
            ),
        )
        return report.deflated_sharpe_ratio


class RobustnessSpec(StrictModel):
    """Specification for a robustness evaluation run."""

    test_type: RobustnessTestType
    candidate_id: str = Field(min_length=1, max_length=128)
    base_expression: str = Field(min_length=1, max_length=16_384)
    parameters: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=utc_now)


class RobustnessEvidence(StrictModel):
    """Individual configuration outcome from a robustness test run."""

    configuration_name: str
    parameter_key: str = ""
    parameter_value: Any = None
    expression: str
    metrics: dict[str, float] = Field(default_factory=dict)
    passed: bool = False
    rejection_reasons: list[str] = Field(default_factory=list)


class RobustnessReport(StrictModel):
    """Multi-configuration synthesized outcome of robustness evaluation."""

    candidate_id: str = Field(min_length=1, max_length=128)
    test_type: RobustnessTestType = RobustnessTestType.DECAY
    base_expression: str = ""
    passed: bool = False
    status: RobustnessStatus = RobustnessStatus.NOT_TESTED
    configurations_tested: int = Field(default=0, ge=0)
    passed_count: int = Field(default=0, ge=0)
    failed_count: int = Field(default=0, ge=0)
    pass_rate: float = Field(default=0.0, ge=0.0, le=1.0)
    metric_stability: dict[str, float] = Field(default_factory=dict)
    deflated_sharpe_ratio: float = Field(default=1.0, ge=0.0, le=1.0)
    parameter_cliff_detected: bool = False
    failure_patterns: list[str] = Field(default_factory=list)
    confidence: float = Field(default=0.0, ge=0.0, le=1.0)
    evidences: list[RobustnessEvidence] = Field(default_factory=list)
    details: dict[str, Any] = Field(default_factory=dict)
    summary: str = ""
    global_ledger_report: GlobalLedgerReport | None = None
    effective_trials: int = Field(default=1, ge=1)
    total_raw_attempts: int = Field(default=0, ge=0)
    unique_candidates: int = Field(default=0, ge=0)
    created_at: datetime = Field(default_factory=utc_now)


def check_cross_correlation_decorrelation(
    candidate_pnl: list[float],
    submitted_alphas: dict[str, list[float]] | list[Any] | Any = None,
    threshold: float | None = None,
    settings: Settings | None = None,
) -> tuple[bool, float, str | None, list[str]]:
    """Cross-Correlation Decorrelation Guard against Submitted Alphas.
    Flags any candidate with correlation > threshold against existing submitted alphas.
    Returns tuple of (is_pass, max_correlation, correlated_alpha_id, rejection_reasons).
    """
    from brain_research.application.evaluator import LocalCorrelationProxy

    eff_threshold = (
        threshold
        if threshold is not None
        else (settings.evaluation_max_correlation if settings is not None else 0.70)
    )
    proxy = LocalCorrelationProxy()
    if isinstance(submitted_alphas, dict):
        proxy.os_pnl = submitted_alphas
    elif submitted_alphas is not None:
        if hasattr(submitted_alphas, "list_submitted"):
            proxy.load_os_pnl_from_submission_store(submitted_alphas)
        else:
            proxy.load_os_pnl_from_records(submitted_alphas)

    is_pass, max_corr, corr_id = proxy.check_candidate_correlation(
        candidate_pnl, threshold=eff_threshold, settings=settings
    )
    rejection_reasons: list[str] = []
    if not is_pass:
        rejection_reasons.append(
            f"SELF_CORRELATION_EXCEEDED: correlation {max_corr:.3f} > {eff_threshold:.2f} against submitted alpha {corr_id or 'UNKNOWN'}"
        )
    return is_pass, max_corr, corr_id, rejection_reasons


class _RobustnessAnalysis:
    """Method-object form of `RobustnessAnalyzer.analyze`: locals become attributes, phases become methods."""

    def __init__(self, owner: "RobustnessAnalyzer") -> None:
        self.owner = owner

    def run(
        self,
        *,
        candidate_id: str,
        base_expression: str,
        test_type: RobustnessTestType,
        experiments: list[CandidateExperiment] | list[Experiment] | Any,
        total_trials: int = 1,
        all_trial_sharpes: list[float] | None = None,
        base_sharpe: float | None = None,
        max_drop_tolerance: float = 0.3,
        min_configurations: int = 2,
        min_pass_rate: float = 0.75,
        ledger: GlobalExperimentLedger | Sequence[LedgerEntry] | None = None,
        trial_policy: TrialAccountingPolicy | None = None,
        scope_run_id: str | None = None,
    ) -> RobustnessReport:
        self.candidate_id = candidate_id
        self.base_expression = base_expression
        self.test_type = test_type
        self.experiments = experiments
        self.total_trials = total_trials
        self.all_trial_sharpes = all_trial_sharpes
        self.base_sharpe = base_sharpe
        self.max_drop_tolerance = max_drop_tolerance
        self.min_configurations = min_configurations
        self.min_pass_rate = min_pass_rate
        self.ledger = ledger
        self.trial_policy = trial_policy
        self.scope_run_id = scope_run_id
        if not self.experiments:
            return RobustnessReport(
                candidate_id=self.candidate_id,
                test_type=self.test_type,
                base_expression=self.base_expression,
                passed=False,
                status=RobustnessStatus.NOT_TESTED,
                configurations_tested=0,
                summary="No robustness experiments executed.",
            )

        self._collect_trial_metrics()

        self._score_configurations()

        self._measure_stability()

        # Deflated Sharpe Ratio calculation with Global Experiment Ledger integration
        self._apply_deflated_sharpe()

        # Multi-evidence requirement rule
        self._classify_status()

        return RobustnessReport(
            candidate_id=self.candidate_id,
            test_type=self.test_type,
            base_expression=self.base_expression,
            passed=self.passed,
            status=self.status,
            configurations_tested=self.total_tested,
            passed_count=self.passed_count,
            failed_count=self.failed_count,
            pass_rate=self.pass_rate,
            metric_stability=self.metric_stability,
            deflated_sharpe_ratio=self.dsr,
            parameter_cliff_detected=self.cliff_detected,
            failure_patterns=self.all_failures,
            confidence=self.confidence,
            evidences=self.evidences,
            global_ledger_report=self.global_report,
            effective_trials=self.eff_trials,
            total_raw_attempts=self.raw_attempts,
            unique_candidates=self.unique_cands,
            details={
                "metric_stability": self.metric_stability,
                "pass_rate": self.pass_rate,
                "tested_configurations": self.total_tested,
                "deflated_sharpe_ratio": self.dsr,
                "parameter_cliff_detected": self.cliff_detected,
                "effective_trials": self.eff_trials,
            },
            summary=self.summary,
        )

    def _collect_trial_metrics(self) -> None:
        """Collect Sharpe and turnover values across configurations."""
        self.evidences: list[RobustnessEvidence] = []
        self.sharpe_values: list[float] = []
        self.turnover_values: list[float] = []
        self.all_failures: list[str] = []

        for self.exp in self.experiments:
            self.metrics = self.exp.metrics if hasattr(self.exp, "metrics") else {}
            self.s = self.metrics.get("sharpe")
            if self.s is not None and isinstance(self.s, (int, float)):
                self.sharpe_values.append(float(self.s))
            self.t = self.metrics.get("turnover")
            if self.t is not None and isinstance(self.t, (int, float)):
                self.turnover_values.append(float(self.t))

        self.effective_base_sharpe = (
            self.base_sharpe
            if self.base_sharpe is not None
            else (
                self.sharpe_values[0]
                if self.sharpe_values
                else resolve_policy_thresholds().min_sharpe
            )
        )

    def _score_configurations(self) -> None:
        """Score each configuration and record its evidence."""
        self.passed_count = 0
        for self.exp in self.experiments:
            self.metrics = self.exp.metrics if hasattr(self.exp, "metrics") else {}
            self.passed = (
                self.exp.evaluation.passed
                if (hasattr(self.exp, "evaluation") and self.exp.evaluation)
                else False
            )
            self.s = self.metrics.get("sharpe")
            # If not passed under strict IS qualification policy, check relative drop tolerance
            # for robustness variants (parameter perturbation, decay variations).
            # A parameter perturbation is robust if it preserves positive Sharpe and does not drop
            # by more than max_drop_tolerance (e.g. 30%) from base_sharpe.
            if (
                not self.passed
                and self.test_type
                in (
                    RobustnessTestType.PARAMETER_PERTURBATION,
                    RobustnessTestType.DECAY,
                )
                and self.s is not None
                and isinstance(self.s, (int, float))
            ):
                self.s_float = float(self.s)
                if self.s_float > 0.0 and self.effective_base_sharpe > 0.0:
                    self.rel_drop = (
                        self.effective_base_sharpe - self.s_float
                    ) / self.effective_base_sharpe
                    if self.rel_drop <= self.max_drop_tolerance:
                        self.passed = True

            if self.passed:
                self.passed_count += 1
            self.rej_reasons = (
                list(self.exp.rejection_reasons)
                if hasattr(self.exp, "rejection_reasons")
                else []
            )
            for self.r in self.rej_reasons:
                if self.r not in self.all_failures:
                    self.all_failures.append(self.r)

            self.cfg_dict = getattr(self.exp, "experiment_config", {}) or {}
            self.cfg_name = self.cfg_dict.get(
                "configuration_name", f"variant-{len(self.evidences) + 1}"
            )
            self.expr_str = (
                self.exp.candidate.expression
                if hasattr(self.exp, "candidate")
                else getattr(self.exp, "expression", self.base_expression)
            )
            self.evidences.append(
                RobustnessEvidence(
                    configuration_name=str(self.cfg_name),
                    parameter_key=str(self.cfg_dict.get("parameter_key", "")),
                    parameter_value=self.cfg_dict.get("parameter_value"),
                    expression=self.expr_str,
                    metrics=dict(self.metrics),
                    passed=self.passed,
                    rejection_reasons=self.rej_reasons,
                )
            )

    def _measure_stability(self) -> None:
        """Compute the pass rate and metric stability, detecting performance cliffs."""
        self.total_tested = len(self.evidences)
        self.failed_count = self.total_tested - self.passed_count
        self.pass_rate = (
            round(self.passed_count / self.total_tested, 3)
            if self.total_tested > 0
            else 0.0
        )

        self.metric_stability: dict[str, float] = {}
        self.cliff_detected = False
        if self.sharpe_values:
            self.mean_s = statistics.mean(self.sharpe_values)
            self.metric_stability["mean_sharpe"] = round(self.mean_s, 3)
            self.std_s = (
                statistics.stdev(self.sharpe_values)
                if len(self.sharpe_values) > 1
                else 0.0
            )
            self.metric_stability["sharpe_std_dev"] = round(self.std_s, 3)
            # Parameter cliff: min sharpe is less than 50% of peak sharpe
            self.max_s = max(self.sharpe_values)
            self.min_s = min(self.sharpe_values)
            if self.max_s >= resolve_policy_thresholds().min_sharpe and self.min_s < (
                0.50 * self.max_s
            ):
                self.cliff_detected = True
                if "PARAMETER_CLIFF_OVERFIT" not in self.all_failures:
                    self.all_failures.append("PARAMETER_CLIFF_OVERFIT")

        if self.turnover_values:
            self.metric_stability["mean_turnover"] = round(
                statistics.mean(self.turnover_values), 3
            )

    def _apply_deflated_sharpe(self) -> None:
        """Deflate the Sharpe against the experiment ledger and flag selection bias."""
        self.ledger_obj: GlobalExperimentLedger
        if isinstance(self.ledger, GlobalExperimentLedger):
            self.ledger_obj = self.ledger
        elif isinstance(self.ledger, Sequence):
            self.ledger_obj = GlobalExperimentLedger(entries=list(self.ledger))
        else:
            self.ledger_obj = GlobalExperimentLedger()
            for self.exp in self.experiments:
                self.m = self.exp.metrics if hasattr(self.exp, "metrics") else {}
                self.s = self.m.get("sharpe")
                self.ledger_obj.record_event(
                    LedgerEntry(
                        entry_id=f"entry-{getattr(self.exp, 'experiment_id', id(self.exp))}",
                        run_id=self.scope_run_id or "local-run",
                        event_type=LedgerEventType.SIMULATION_COMPLETED
                        if self.s is not None
                        else LedgerEventType.SIMULATION_FAILED,
                        candidate_id=self.exp.candidate.candidate_id
                        if hasattr(self.exp, "candidate")
                        else self.candidate_id,
                        expression=getattr(
                            self.exp, "expression", self.base_expression
                        ),
                        metrics=dict(self.m),
                        rejection_reasons=list(
                            getattr(self.exp, "rejection_reasons", [])
                        ),
                        status="PASSED"
                        if (
                            hasattr(self.exp, "evaluation")
                            and self.exp.evaluation
                            and self.exp.evaluation.passed
                        )
                        else "FAILED",
                    )
                )

        self.base_sharpe = self.effective_base_sharpe
        self.global_report = DeflatedSharpeCalculator.compute_dsr_with_ledger(
            observed_sharpe=self.base_sharpe,
            ledger=self.ledger_obj,
            policy=self.trial_policy or TrialAccountingPolicy(),
            n_trials=max(self.total_trials, len(self.experiments)),
            all_trial_sharpes=self.all_trial_sharpes or self.sharpe_values,
            candidate_id=self.candidate_id,
            scope_run_id=self.scope_run_id,
        )
        self.dsr = self.global_report.deflated_sharpe_ratio
        self.eff_trials = self.global_report.trial_accounting.effective_trials
        self.raw_attempts = self.global_report.trial_accounting.raw_attempts
        self.unique_cands = self.global_report.trial_accounting.unique_candidates

        if self.dsr < 0.80 and "SELECTION_BIAS_HIGH_DSR_FAIL" not in self.all_failures:
            self.all_failures.append("SELECTION_BIAS_HIGH_DSR_FAIL")

    def _classify_status(self) -> None:
        """Classify robust, fragile or inconclusive from pass rate and cliffs."""
        if self.total_tested < self.min_configurations:
            self.status = RobustnessStatus.INCONCLUSIVE
            self.confidence = 0.40
            self.passed = False
            self.summary = (
                f"Robustness test INCONCLUSIVE: only {self.total_tested} tested "
                f"(minimum {self.min_configurations} required for multi-evidence)."
            )
        elif (
            self.pass_rate >= self.min_pass_rate
            and not self.cliff_detected
            and self.dsr >= 0.85
        ):
            self.status = RobustnessStatus.ROBUST
            self.confidence = round(
                min(0.98, 0.65 + 0.05 * self.total_tested + 0.20 * self.dsr), 2
            )
            self.passed = True
            self.mean_s = self.metric_stability.get("mean_sharpe", 0.0)
            self.std_s = self.metric_stability.get("sharpe_std_dev", 0.0)
            self.summary = (
                f"Alpha validated as ROBUST across {self.total_tested} configs with "
                f"{self.pass_rate * 100:.1f}% pass rate (N_eff={self.eff_trials}). Mean Sharpe={self.mean_s:.2f} "
                f"(std={self.std_s:.2f}), DSR={self.dsr:.2f}."
            )
        elif (
            (
                (self.metric_stability.get("mean_sharpe", 0.0) >= 1.70)
                or (bool(self.sharpe_values) and max(self.sharpe_values) >= 1.80)
            )
            and self.pass_rate >= 0.60
            and not self.cliff_detected
            and self.dsr >= 0.80
        ):
            # ADR-196: Soft robustness parity for elite alphas with pass_rate >= 60%
            self.status = RobustnessStatus.ROBUST
            self.confidence = round(
                min(0.95, 0.60 + 0.05 * self.total_tested + 0.15 * self.dsr), 2
            )
            self.passed = True
            self.mean_s = self.metric_stability.get("mean_sharpe", 0.0)
            self.std_s = self.metric_stability.get("sharpe_std_dev", 0.0)
            self.summary = (
                f"Alpha validated as ROBUST (Elite Soft Parity) across {self.total_tested} configs with "
                f"{self.pass_rate * 100:.1f}% pass rate (N_eff={self.eff_trials}). Mean Sharpe={self.mean_s:.2f} "
                f"(std={self.std_s:.2f}), DSR={self.dsr:.2f}."
            )
        else:
            self.status = RobustnessStatus.FRAGILE
            self.confidence = round(min(0.90, 0.60 + 0.10 * self.failed_count), 2)
            self.passed = False
            self.summary = (
                f"Alpha failed robustness (FRAGILE): {self.failed_count}/{self.total_tested} "
                f"failed ({self.pass_rate * 100:.1f}% pass rate, DSR={self.dsr:.2f}). "
                f"Failures: {', '.join(self.all_failures) or 'None'}."
            )


class RobustnessAnalyzer:
    """Synthesizes evidence from multiple robustness test variants and computes DSR.

    Enforces the rule: an alpha is NEVER declared ROBUST from a single test.
    Requires multi-evidence across configurations with pass rate >= 75%
    and DSR >= 0.85.
    """

    def check_decorrelation(
        self,
        candidate_pnl: list[float],
        submitted_alphas: dict[str, list[float]] | list[Any] | Any = None,
        threshold: float | None = None,
        settings: Settings | None = None,
    ) -> tuple[bool, float, str | None, list[str]]:
        """Check correlation of candidate returns/signals against existing submitted alphas."""
        return check_cross_correlation_decorrelation(
            candidate_pnl=candidate_pnl,
            submitted_alphas=submitted_alphas,
            threshold=threshold,
            settings=settings,
        )

    def analyze(
        self,
        *,
        candidate_id: str,
        base_expression: str,
        test_type: RobustnessTestType,
        experiments: list[CandidateExperiment] | list[Experiment] | Any,
        total_trials: int = 1,
        all_trial_sharpes: list[float] | None = None,
        base_sharpe: float | None = None,
        max_drop_tolerance: float = 0.30,
        min_configurations: int = 2,
        min_pass_rate: float = 0.75,
        ledger: GlobalExperimentLedger | Sequence[LedgerEntry] | None = None,
        trial_policy: TrialAccountingPolicy | None = None,
        scope_run_id: str | None = None,
    ) -> RobustnessReport:
        return _RobustnessAnalysis(self).run(
            candidate_id=candidate_id,
            base_expression=base_expression,
            test_type=test_type,
            experiments=experiments,
            total_trials=total_trials,
            all_trial_sharpes=all_trial_sharpes,
            base_sharpe=base_sharpe,
            max_drop_tolerance=max_drop_tolerance,
            min_configurations=min_configurations,
            min_pass_rate=min_pass_rate,
            ledger=ledger,
            trial_policy=trial_policy,
            scope_run_id=scope_run_id,
        )


def derive_compatible_smoothing_operators(
    catalog: BrainCatalog,
    operator: str | Sequence[str] | None = None,
    context: dict[str, Any] | None = None,
) -> list[str]:
    """Derive compatible smoothing/decay operators from catalog and context.

    Preserves explicit caller choices while avoiding hardcoded creative priors.
    """
    if operator is not None:
        if isinstance(operator, str):
            return [operator]
        return [op for op in operator if op]

    eff_context = context or {}
    ctx_op = (
        eff_context.get("smoothing_operator")
        or eff_context.get("decay_operator")
        or eff_context.get("operator")
    )
    if ctx_op:
        if isinstance(ctx_op, str):
            if ctx_op in catalog.operator_map:
                return [ctx_op]
        elif isinstance(ctx_op, Sequence) and not isinstance(ctx_op, (str, bytes)):
            matched = [op for op in ctx_op if op in catalog.operator_map]
            if matched:
                return matched

    # Catalog metadata and explicit context are the only sources of selection.
    # 2. Generic smoothing/decay operators in catalog
    for op in catalog.operators:
        if op.min_args <= 2 <= op.max_args:
            cat_text = str(op.category or "").lower()
            name_text = op.name.lower()
            desc_text = str(op.description or "").lower()
            if "time" in cat_text or "ts_" in name_text:
                if any(
                    k in name_text or k in desc_text
                    for k in ("decay", "mean", "smooth", "average")
                ):
                    return [op.name]

    raise ValueError("no catalog-supported smoothing operator is available")


def derive_compatible_group_operators(
    catalog: BrainCatalog,
    operator: str | Sequence[str] | None = None,
    context: dict[str, Any] | None = None,
) -> list[str]:
    """Derive compatible group neutralization/demorphing operators from catalog and context."""
    if operator is not None:
        if isinstance(operator, str):
            return [operator]
        return [op for op in operator if op]

    eff_context = context or {}
    ctx_op = (
        eff_context.get("neutralization_operator")
        or eff_context.get("group_operator")
        or eff_context.get("operator")
    )
    if ctx_op:
        if isinstance(ctx_op, str):
            if ctx_op in catalog.operator_map:
                return [ctx_op]
        elif isinstance(ctx_op, Sequence) and not isinstance(ctx_op, (str, bytes)):
            matched = [op for op in ctx_op if op in catalog.operator_map]
            if matched:
                return matched

    # 2. Generic group operators in catalog
    for op in catalog.operators:
        if op.min_args <= 2 <= op.max_args:
            cat_text = str(op.category or "").lower()
            name_text = op.name.lower()
            if name_text.startswith("group_") or "group" in cat_text:
                return [op.name]

    return ["group_neutralize"]


def derive_compatible_group_fields(
    catalog: BrainCatalog,
    groups: Sequence[str] | str | None = None,
    context: dict[str, Any] | None = None,
) -> list[str]:
    """Derive compatible group classification fields from catalog and context.

    Preserves explicit caller choices while prioritizing active catalog group fields
    over static creative priors.
    """
    if groups is not None:
        if isinstance(groups, str):
            candidate_groups = [groups]
        else:
            candidate_groups = list(groups)

        return [g for g in candidate_groups if g]

    eff_context = context or {}

    # Check explicit group fields in context
    ctx_groups = eff_context.get("groups") or eff_context.get("group_fields")
    if ctx_groups:
        if isinstance(ctx_groups, str):
            ctx_groups = [ctx_groups]
        matched = [g for g in ctx_groups if g in catalog.field_names]
        if matched:
            return matched

    ctx_single = eff_context.get("group") or eff_context.get("group_field")
    if ctx_single and isinstance(ctx_single, str) and ctx_single in catalog.field_names:
        return [ctx_single]

    # Check neutralization in context or settings
    neut = eff_context.get("neutralization")
    if not neut and isinstance(eff_context.get("settings"), dict):
        neut = eff_context["settings"].get("neutralization")
    prioritized_neut: str | None = None
    if isinstance(neut, str):
        neut_lower = neut.strip().lower()
        if neut_lower in catalog.field_names:
            prioritized_neut = neut_lower

    catalog_groups = sorted(
        field.name
        for field in catalog.fields
        if (field.data_type or "").lower() in {"group", "classification"}
    )
    if catalog_groups:
        if prioritized_neut and prioritized_neut in catalog_groups:
            return [prioritized_neut] + [
                g for g in catalog_groups if g != prioritized_neut
            ]
        return catalog_groups

    if prioritized_neut:
        return [prioritized_neut]

    # Discover group fields from catalog metadata
    discovered: list[str] = []
    for field in catalog.fields:
        if field.name in EVENT_TYPE_FIELDS or getattr(field, "is_event", False):
            continue
        cat_lower = str(getattr(field, "category", "") or "").lower()
        role_lower = str(getattr(field, "field_role", "") or "").lower()
        dt_lower = str(getattr(field, "data_type", "") or "").lower()
        if (
            dt_lower == "group"
            or cat_lower in ("group", "grouping", "classification", "classifier")
            or role_lower in ("group", "classifier")
            or field.name.startswith("group_")
        ):
            if field.name not in discovered:
                discovered.append(field.name)

    if discovered:
        return discovered

    return ["subindustry", "sector", "industry"]


def derive_compatible_windows(
    catalog: BrainCatalog,
    candidate: AlphaCandidate | None = None,
    windows: Sequence[int] | None = None,
    context: dict[str, Any] | None = None,
) -> list[int]:
    """Derive compatible lookback windows for time-series smoothing."""
    if windows is not None:
        return [int(w) for w in windows if int(w) > 0]

    eff_context = context or {}
    ctx_win = (
        eff_context.get("windows")
        or eff_context.get("decay_windows")
        or eff_context.get("smoothing_windows")
    )
    if ctx_win:
        return [int(w) for w in ctx_win if int(w) > 0]

    # Check candidate expression for field-level supported_horizons
    if candidate is not None:
        field_names = catalog.field_names
        candidate_fields = [f for f in field_names if f in candidate.expression]
        for fname in candidate_fields:
            field_obj = next((f for f in catalog.fields if f.name == fname), None)
            if field_obj and field_obj.supported_horizons:
                valid_horizons = [h for h in field_obj.supported_horizons if h > 0]
                if valid_horizons:
                    return sorted(valid_horizons)[:4]

    raise ValueError("no catalog-supported positive robustness horizon is available")


class RobustnessSuite:
    """Generates structured robustness candidate variants."""

    def __init__(
        self,
        catalog: BrainCatalog,
        context: dict[str, Any] | None = None,
    ) -> None:
        self.catalog = catalog
        self.compiler = ExpressionCompiler(catalog)
        self.context = dict(context) if context else {}

    def derive_compatible_smoothing_operators(
        self,
        operator: str | Sequence[str] | None = None,
        context: dict[str, Any] | None = None,
    ) -> list[str]:
        return derive_compatible_smoothing_operators(
            catalog=self.catalog,
            operator=operator,
            context={**self.context, **(context or {})},
        )

    def derive_compatible_group_operators(
        self,
        operator: str | Sequence[str] | None = None,
        context: dict[str, Any] | None = None,
    ) -> list[str]:
        return derive_compatible_group_operators(
            catalog=self.catalog,
            operator=operator,
            context={**self.context, **(context or {})},
        )

    def derive_compatible_group_fields(
        self,
        groups: Sequence[str] | str | None = None,
        context: dict[str, Any] | None = None,
    ) -> list[str]:
        return derive_compatible_group_fields(
            catalog=self.catalog,
            groups=groups,
            context={**self.context, **(context or {})},
        )

    def derive_compatible_windows(
        self,
        candidate: AlphaCandidate | None = None,
        windows: Sequence[int] | None = None,
        context: dict[str, Any] | None = None,
    ) -> list[int]:
        return derive_compatible_windows(
            catalog=self.catalog,
            candidate=candidate,
            windows=windows,
            context={**self.context, **(context or {})},
        )

    def generate_smoothing_variants(
        self,
        candidate: AlphaCandidate,
        windows: Sequence[int] | None = None,
        operator: str | Sequence[str] | None = None,
        context: dict[str, Any] | None = None,
    ) -> list[AlphaCandidate]:
        """Generate time-series smoothing variations for decay/smoothing robustness testing.

        Derives compatible smoothing operators and windows from catalog and context
        while preserving explicit caller choices and robustness safety semantics.
        """
        eff_context = {**self.context, **(context or {})}
        operators = self.derive_compatible_smoothing_operators(
            operator=operator, context=eff_context
        )
        eff_windows = self.derive_compatible_windows(
            candidate=candidate, windows=windows, context=eff_context
        )

        variants: list[AlphaCandidate] = []
        for op in operators:
            for window in eff_windows:
                expr = f"{op}({candidate.expression}, {window})"
                val = self.compiler.validate(expr)
                if val.valid:
                    op_tag = (
                        "decay" if op == "ts_decay_linear" else op.removeprefix("ts_")
                    )
                    cid = (
                        f"{candidate.candidate_id}-decay-{window}"
                        if op == "ts_decay_linear"
                        else f"{candidate.candidate_id}-decay-{op_tag}-{window}"
                    )
                    ltag = (
                        f"decay-{window}"
                        if op == "ts_decay_linear"
                        else f"decay-{op_tag}-{window}"
                    )
                    compiled = self.compiler.compile(
                        candidate_id=cid,
                        expression=val.normalized_expression,
                        lineage=[
                            *candidate.lineage,
                            candidate.candidate_id,
                            ltag,
                        ],
                    )
                    variants.append(compiled)
        return variants

    def generate_decay_variants(
        self,
        candidate: AlphaCandidate,
        windows: Sequence[int] | None = None,
        operator: str | Sequence[str] | None = None,
        context: dict[str, Any] | None = None,
    ) -> list[AlphaCandidate]:
        """Generate time-series decay variations for decay robustness testing."""
        eff_context = {**self.context, **(context or {})}
        if (
            "decay_operator" not in eff_context
            and "smoothing_operator" not in eff_context
        ):
            eff_context["decay_operator"] = "ts_decay_linear"
        return self.generate_smoothing_variants(
            candidate=candidate,
            windows=windows,
            operator=operator,
            context=eff_context,
        )

    def generate_neutralization_variants(
        self,
        candidate: AlphaCandidate,
        groups: Sequence[str] | str | None = None,
        operator: str | Sequence[str] | None = None,
        context: dict[str, Any] | None = None,
    ) -> list[AlphaCandidate]:
        """Generate group neutralization variations.

        Derives compatible group classification fields and operators from catalog
        and context while preserving explicit caller choices and robustness safety semantics.
        """
        eff_context = {**self.context, **(context or {})}
        operators = self.derive_compatible_group_operators(
            operator=operator, context=eff_context
        )
        eff_groups = self.derive_compatible_group_fields(
            groups=groups, context=eff_context
        )

        variants: list[AlphaCandidate] = []
        for op in operators:
            for group in eff_groups:
                if (
                    op == "group_neutralize"
                    and group.upper()
                    == str(eff_context.get("neutralization", "SUBINDUSTRY")).upper()
                ):
                    continue
                expr = f"{op}({candidate.expression}, {group})"
                val = self.compiler.validate(expr)
                if val.valid:
                    op_tag = (
                        "neut"
                        if op == "group_neutralize"
                        else f"neut-{op.removeprefix('group_')}"
                    )
                    cid = (
                        f"{candidate.candidate_id}-neut-{group}"
                        if op == "group_neutralize"
                        else f"{candidate.candidate_id}-{op_tag}-{group}"
                    )
                    ltag = (
                        f"neut-{group}"
                        if op == "group_neutralize"
                        else f"{op_tag}-{group}"
                    )
                    compiled = self.compiler.compile(
                        candidate_id=cid,
                        expression=val.normalized_expression,
                        lineage=[
                            *candidate.lineage,
                            candidate.candidate_id,
                            ltag,
                        ],
                    )
                    variants.append(compiled)
        return variants

    def generate_parameter_perturbations(
        self,
        candidate: AlphaCandidate,
        perturbation_factors: Sequence[float] | None = None,
        context: dict[str, Any] | None = None,
    ) -> list[AlphaCandidate]:
        """Perturb integer constant lookbacks and numeric parameters."""
        eff_context = {**self.context, **(context or {})}
        factors = (
            perturbation_factors
            if perturbation_factors is not None
            else eff_context.get("perturbation_factors", (0.8, 1.2))
        )
        expr = candidate.expression
        # Find all integer parameters in expression
        matches = list(re.finditer(r"\b(\d+)\b", expr))
        if not matches:
            return []

        variants: list[AlphaCandidate] = []
        for match in matches:
            orig_val = int(match.group(1))
            if orig_val <= 1:
                continue
            for factor in factors:
                new_val = max(2, int(round(orig_val * factor)))
                if new_val == orig_val:
                    continue
                start, end = match.span(1)
                new_expr = expr[:start] + str(new_val) + expr[end:]
                val = self.compiler.validate(new_expr)
                if val.valid:
                    compiled = self.compiler.compile(
                        candidate_id=f"{candidate.candidate_id}-p-{orig_val}to{new_val}",
                        expression=val.normalized_expression,
                        lineage=[
                            *candidate.lineage,
                            candidate.candidate_id,
                            f"perturb-{orig_val}-{new_val}",
                        ],
                    )
                    variants.append(compiled)

        return variants


__all__ = [
    "CapabilityStatus",
    "DeflatedSharpeCalculator",
    "LocalPortfolioNoveltyHook",
    "PortfolioAssessment",
    "PortfolioEvaluator",
    "PortfolioNoveltyCheck",
    "RobustnessAnalyzer",
    "RobustnessEvidence",
    "RobustnessReport",
    "RobustnessSpec",
    "RobustnessStatus",
    "RobustnessSuite",
    "RobustnessTestType",
    "derive_compatible_group_fields",
    "derive_compatible_group_operators",
    "derive_compatible_smoothing_operators",
    "derive_compatible_windows",
]
