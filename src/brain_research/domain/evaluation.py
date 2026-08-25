"""Versioned evaluation policy for simulation and submission gates."""

from __future__ import annotations

from collections.abc import Callable
from math import isfinite
from typing import Any

from pydantic import Field

from brain_research.domain.models import EvaluationDecision, StrictModel


class EvaluationPolicy(StrictModel):
    """Explicit metric thresholds; absent thresholds are intentionally neutral."""

    version: str = Field(min_length=1, max_length=128)
    min_sharpe: float | None = None
    min_fitness: float | None = None
    max_turnover: float | None = None
    max_drawdown: float | None = None
    min_margin: float | None = None
    max_self_correlation: float | None = None
    require_metrics: list[str] = Field(default_factory=list)
    require_authoritative_metrics: bool = False
    reject_grades: list[str] = Field(default_factory=lambda: ["INFERIOR"])


def evaluate_simulation(
    *,
    candidate_id: str,
    metrics: dict[str, float],
    policy: EvaluationPolicy,
    metrics_source: str | None = None,
    quality_grade: str | None = None,
    checks: list[dict[str, Any]] | None = None,
) -> EvaluationDecision:
    """Return a deterministic decision and never mutate policy to fit a result."""

    reasons: list[str] = []
    if policy.require_authoritative_metrics and metrics_source != "worldquant_api":
        reasons.append("NON_AUTHORITATIVE_METRICS")
    external_checks = checks or []
    if quality_grade in policy.reject_grades:
        reasons.append(f"REJECTED_GRADE:{quality_grade}")
    for external_check in external_checks:
        if external_check.get("result") == "FAIL":
            name = external_check.get("name", "UNKNOWN")
            reasons.append(f"WQ_CHECK_FAILED:{name}")
    finite_metrics = {
        name: value
        for name, value in metrics.items()
        if isinstance(value, (int, float)) and isfinite(value)
    }
    missing = sorted(set(policy.require_metrics) - finite_metrics.keys())
    reasons.extend(f"MISSING_METRIC:{name}" for name in missing)

    def check_threshold(
        name: str,
        threshold: float | None,
        predicate: Callable[[float, float], bool],
    ) -> None:
        if threshold is None:
            return
        value = finite_metrics.get(name)
        if value is None:
            reasons.append(f"MISSING_METRIC:{name}")
        elif not predicate(value, threshold):
            reasons.append(f"THRESHOLD_FAILED:{name}")

    check_threshold(
        "sharpe", policy.min_sharpe, lambda value, threshold: value >= threshold
    )
    check_threshold(
        "fitness", policy.min_fitness, lambda value, threshold: value >= threshold
    )
    check_threshold(
        "turnover", policy.max_turnover, lambda value, threshold: value <= threshold
    )
    check_threshold(
        "drawdown", policy.max_drawdown, lambda value, threshold: value <= threshold
    )
    check_threshold(
        "margin", policy.min_margin, lambda value, threshold: value >= threshold
    )
    check_threshold(
        "selfCorrelation",
        policy.max_self_correlation,
        lambda value, threshold: value <= threshold,
    )
    return EvaluationDecision(
        candidate_id=candidate_id,
        policy_version=policy.version,
        passed=not reasons,
        scorecard=finite_metrics,
        rejection_reasons=sorted(set(reasons)),
    )
