"""Versioned evaluation policy for simulation and submission gates."""

from __future__ import annotations

from collections.abc import Callable
from math import isfinite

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


def evaluate_simulation(
    *,
    candidate_id: str,
    metrics: dict[str, float],
    policy: EvaluationPolicy,
) -> EvaluationDecision:
    """Return a deterministic decision and never mutate policy to fit a result."""

    reasons: list[str] = []
    finite_metrics = {
        name: value
        for name, value in metrics.items()
        if isinstance(value, (int, float)) and isfinite(value)
    }
    missing = sorted(set(policy.require_metrics) - finite_metrics.keys())
    reasons.extend(f"MISSING_METRIC:{name}" for name in missing)

    def check(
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

    check("sharpe", policy.min_sharpe, lambda value, threshold: value >= threshold)
    check("fitness", policy.min_fitness, lambda value, threshold: value >= threshold)
    check("turnover", policy.max_turnover, lambda value, threshold: value <= threshold)
    check("drawdown", policy.max_drawdown, lambda value, threshold: value <= threshold)
    check("margin", policy.min_margin, lambda value, threshold: value >= threshold)
    check(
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
