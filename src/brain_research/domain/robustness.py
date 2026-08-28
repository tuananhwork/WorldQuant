"""Robustness and portfolio evaluation hooks and extension points.

This module provides explicit contracts and generators for decay testing,
neutralization testing, parameter sweeps, and portfolio novelty checks without
faking remote WorldQuant correlation/portfolio services when not connected.
"""

from __future__ import annotations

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
    UNIVERSE_SPLIT = "UNIVERSE_SPLIT"
    TIME_STABILITY = "TIME_STABILITY"


class RobustnessStatus(StrEnum):
    ROBUST = "ROBUST"
    FRAGILE = "FRAGILE"
    INCONCLUSIVE = "INCONCLUSIVE"
    NOT_TESTED = "NOT_TESTED"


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
    failure_patterns: list[str] = Field(default_factory=list)
    confidence: float = Field(default=0.0, ge=0.0, le=1.0)
    evidences: list[RobustnessEvidence] = Field(default_factory=list)
    details: dict[str, Any] = Field(default_factory=dict)
    summary: str = ""
    created_at: datetime = Field(default_factory=utc_now)


class RobustnessAnalyzer:
    """Synthesizes evidence from multiple robustness test variants.

    Enforces the rule: an alpha is NEVER declared ROBUST from a single test.
    Requires evidence from >= 2 configurations with pass rate >= 75%
    and confidence >= 0.75.
    """

    def analyze(
        self,
        *,
        candidate_id: str,
        base_expression: str,
        test_type: RobustnessTestType,
        experiments: list[Experiment],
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
                "configuration_name", f"variant-{len(evidences)+1}"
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
        pass_rate = (
            round(passed_count / total_tested, 3) if total_tested > 0 else 0.0
        )

        metric_stability: dict[str, float] = {}
        if sharpe_values:
            metric_stability["mean_sharpe"] = round(statistics.mean(sharpe_values), 3)
            metric_stability["sharpe_std_dev"] = (
                round(statistics.stdev(sharpe_values), 3)
                if len(sharpe_values) > 1
                else 0.0
            )
        if turnover_values:
            metric_stability["mean_turnover"] = round(
                statistics.mean(turnover_values), 3
            )

        # Multi-evidence requirement rule
        if total_tested < min_configurations:
            status = RobustnessStatus.INCONCLUSIVE
            confidence = 0.40
            passed = False
            summary = (
                f"Robustness test INCONCLUSIVE: only {total_tested} tested "
                f"(minimum {min_configurations} required for multi-evidence)."
            )
        elif pass_rate >= min_pass_rate:
            status = RobustnessStatus.ROBUST
            confidence = round(min(0.95, 0.65 + 0.10 * total_tested), 2)
            passed = True
            mean_s = metric_stability.get("mean_sharpe", 0.0)
            std_s = metric_stability.get("sharpe_std_dev", 0.0)
            summary = (
                f"Alpha validated as ROBUST across {total_tested} configs "
                f"with {pass_rate*100:.1f}% pass rate. "
                f"Mean Sharpe={mean_s:.2f} (std={std_s:.2f})."
            )
        else:
            status = RobustnessStatus.FRAGILE
            confidence = round(min(0.90, 0.60 + 0.10 * failed_count), 2)
            passed = False
            summary = (
                f"Alpha failed robustness (FRAGILE): {failed_count}/{total_tested} "
                f"failed ({pass_rate*100:.1f}% pass rate). "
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
            failure_patterns=all_failures,
            confidence=confidence,
            evidences=evidences,
            details={
                "metric_stability": metric_stability,
                "pass_rate": pass_rate,
                "tested_configurations": total_tested,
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
