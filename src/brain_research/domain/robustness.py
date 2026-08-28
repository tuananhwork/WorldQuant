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

from brain_research.domain.alpha import BrainCatalog, ExpressionCompiler
from brain_research.domain.models import (
    AlphaCandidate,
    Experiment,
    StrictModel,
    utc_now,
)
from brain_research.domain.portfolio import (
    CapabilityStatus,
    LocalPortfolioNoveltyHook,
    PortfolioAssessment,
    PortfolioEvaluator,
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
        if n_trials <= 1:
            return 0.99

        if all_trial_sharpes and len(all_trial_sharpes) > 1:
            variance = statistics.variance(all_trial_sharpes)
        else:
            variance = 0.25

        exp_max_s = cls.expected_max_sharpe(n_trials, variance)

        # Standard error of the annualized Sharpe ratio accounting for non-normality
        denom_term = (
            1.0
            - skewness * observed_sharpe
            + ((kurtosis - 1.0) / 4.0) * (observed_sharpe**2)
        )
        denom_term = max(0.01, denom_term)
        se_sharpe = math.sqrt(denom_term / max(10, sample_length - 1))

        if se_sharpe <= 0:
            return 0.5

        test_stat = (observed_sharpe - exp_max_s) / se_sharpe
        dsr = 0.5 * (1.0 + math.erf(test_stat / math.sqrt(2.0)))
        return round(max(0.0, min(1.0, dsr)), 4)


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
    created_at: datetime = Field(default_factory=utc_now)


class RobustnessAnalyzer:
    """Synthesizes evidence from multiple robustness test variants and computes DSR.

    Enforces the rule: an alpha is NEVER declared ROBUST from a single test.
    Requires multi-evidence across configurations with pass rate >= 75%
    and DSR >= 0.85.
    """

    def analyze(
        self,
        *,
        candidate_id: str,
        base_expression: str,
        test_type: RobustnessTestType,
        experiments: list[Experiment],
        total_trials: int = 1,
        all_trial_sharpes: list[float] | None = None,
        min_configurations: int = 2,
        min_pass_rate: float = 0.75,
    ) -> RobustnessReport:
        if not experiments:
            return RobustnessReport(
                candidate_id=candidate_id,
                test_type=test_type,
                base_expression=base_expression,
                passed=False,
                status=RobustnessStatus.NOT_TESTED,
                configurations_tested=0,
                summary="No robustness experiments executed.",
            )

        evidences: list[RobustnessEvidence] = []
        sharpe_values: list[float] = []
        turnover_values: list[float] = []
        all_failures: list[str] = []
        passed_count = 0

        for exp in experiments:
            metrics = exp.metrics
            passed = exp.evaluation.passed if exp.evaluation else False
            if passed:
                passed_count += 1
            for r in exp.rejection_reasons:
                if r not in all_failures:
                    all_failures.append(r)

            s = metrics.get("sharpe")
            if s is not None:
                sharpe_values.append(s)
            t = metrics.get("turnover")
            if t is not None:
                turnover_values.append(t)

            cfg_name = exp.experiment_config.get(
                "configuration_name", f"variant-{len(evidences) + 1}"
            )
            evidences.append(
                RobustnessEvidence(
                    configuration_name=str(cfg_name),
                    parameter_key=str(exp.experiment_config.get("parameter_key", "")),
                    parameter_value=exp.experiment_config.get("parameter_value"),
                    expression=exp.expression,
                    metrics=dict(metrics),
                    passed=passed,
                    rejection_reasons=list(exp.rejection_reasons),
                )
            )

        total_tested = len(evidences)
        failed_count = total_tested - passed_count
        pass_rate = round(passed_count / total_tested, 3) if total_tested > 0 else 0.0

        metric_stability: dict[str, float] = {}
        cliff_detected = False
        if sharpe_values:
            mean_s = statistics.mean(sharpe_values)
            metric_stability["mean_sharpe"] = round(mean_s, 3)
            std_s = statistics.stdev(sharpe_values) if len(sharpe_values) > 1 else 0.0
            metric_stability["sharpe_std_dev"] = round(std_s, 3)
            # Parameter cliff: min sharpe is less than 50% of peak sharpe
            max_s = max(sharpe_values)
            min_s = min(sharpe_values)
            if max_s >= 1.25 and min_s < (0.50 * max_s):
                cliff_detected = True
                if "PARAMETER_CLIFF_OVERFIT" not in all_failures:
                    all_failures.append("PARAMETER_CLIFF_OVERFIT")

        if turnover_values:
            metric_stability["mean_turnover"] = round(
                statistics.mean(turnover_values), 3
            )

        # Deflated Sharpe Ratio calculation
        base_sharpe = sharpe_values[0] if sharpe_values else 1.25
        dsr = DeflatedSharpeCalculator.compute_dsr(
            observed_sharpe=base_sharpe,
            n_trials=max(total_trials, len(experiments)),
            all_trial_sharpes=all_trial_sharpes,
        )

        if dsr < 0.80 and "SELECTION_BIAS_HIGH_DSR_FAIL" not in all_failures:
            all_failures.append("SELECTION_BIAS_HIGH_DSR_FAIL")

        # Multi-evidence requirement rule
        if total_tested < min_configurations:
            status = RobustnessStatus.INCONCLUSIVE
            confidence = 0.40
            passed = False
            summary = (
                f"Robustness test INCONCLUSIVE: only {total_tested} tested "
                f"(minimum {min_configurations} required for multi-evidence)."
            )
        elif pass_rate >= min_pass_rate and not cliff_detected and dsr >= 0.85:
            status = RobustnessStatus.ROBUST
            confidence = round(min(0.98, 0.65 + 0.05 * total_tested + 0.20 * dsr), 2)
            passed = True
            mean_s = metric_stability.get("mean_sharpe", 0.0)
            std_s = metric_stability.get("sharpe_std_dev", 0.0)
            summary = (
                f"Alpha validated as ROBUST across {total_tested} configs with "
                f"{pass_rate * 100:.1f}% pass rate. Mean Sharpe={mean_s:.2f} "
                f"(std={std_s:.2f}), DSR={dsr:.2f}."
            )
        else:
            status = RobustnessStatus.FRAGILE
            confidence = round(min(0.90, 0.60 + 0.10 * failed_count), 2)
            passed = False
            summary = (
                f"Alpha failed robustness (FRAGILE): {failed_count}/{total_tested} "
                f"failed ({pass_rate * 100:.1f}% pass rate, DSR={dsr:.2f}). "
                f"Failures: {', '.join(all_failures) or 'None'}."
            )

        return RobustnessReport(
            candidate_id=candidate_id,
            test_type=test_type,
            base_expression=base_expression,
            passed=passed,
            status=status,
            configurations_tested=total_tested,
            passed_count=passed_count,
            failed_count=failed_count,
            pass_rate=pass_rate,
            metric_stability=metric_stability,
            deflated_sharpe_ratio=dsr,
            parameter_cliff_detected=cliff_detected,
            failure_patterns=all_failures,
            confidence=confidence,
            evidences=evidences,
            details={
                "metric_stability": metric_stability,
                "pass_rate": pass_rate,
                "tested_configurations": total_tested,
                "deflated_sharpe_ratio": dsr,
                "parameter_cliff_detected": cliff_detected,
            },
            summary=summary,
        )


class RobustnessSuite:
    """Generates structured robustness candidate variants."""

    def __init__(self, catalog: BrainCatalog) -> None:
        self.compiler = ExpressionCompiler(catalog)

    def generate_decay_variants(
        self,
        candidate: AlphaCandidate,
        windows: Sequence[int] = (3, 5, 10, 20),
    ) -> list[AlphaCandidate]:
        """Generate time-series decay variations for decay robustness testing."""
        variants: list[AlphaCandidate] = []
        for window in windows:
            expr = f"ts_decay_linear({candidate.expression}, {window})"
            val = self.compiler.validate(expr)
            if val.valid:
                compiled = self.compiler.compile(
                    candidate_id=f"{candidate.candidate_id}-decay-{window}",
                    expression=val.normalized_expression,
                    lineage=[
                        *candidate.lineage,
                        candidate.candidate_id,
                        f"decay-{window}",
                    ],
                )
                variants.append(compiled)
        return variants

    def generate_neutralization_variants(
        self,
        candidate: AlphaCandidate,
        groups: Sequence[str] = ("subindustry", "sector", "industry"),
    ) -> list[AlphaCandidate]:
        """Generate group neutralization variations."""
        variants: list[AlphaCandidate] = []
        for group in groups:
            expr = f"group_neutralize({candidate.expression}, {group})"
            val = self.compiler.validate(expr)
            if val.valid:
                compiled = self.compiler.compile(
                    candidate_id=f"{candidate.candidate_id}-neut-{group}",
                    expression=val.normalized_expression,
                    lineage=[
                        *candidate.lineage,
                        candidate.candidate_id,
                        f"neut-{group}",
                    ],
                )
                variants.append(compiled)
        return variants

    def generate_parameter_perturbations(
        self,
        candidate: AlphaCandidate,
        perturbation_factors: Sequence[float] = (0.8, 1.2),
    ) -> list[AlphaCandidate]:
        """Perturb integer constant lookbacks and numeric parameters."""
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
            for factor in perturbation_factors:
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

    def generate_parameter_sweep(
        self,
        template: str,
        param_placeholder: str,
        values: Sequence[int | float],
        base_id: str = "sweep",
    ) -> list[AlphaCandidate]:
        """Generate variants across a numeric parameter grid."""
        variants: list[AlphaCandidate] = []
        for val in values:
            expr = template.replace(param_placeholder, str(val))
            val_report = self.compiler.validate(expr)
            if val_report.valid:
                compiled = self.compiler.compile(
                    candidate_id=f"{base_id}-{val}",
                    expression=val_report.normalized_expression,
                    lineage=[base_id, f"param-{val}"],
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
]
