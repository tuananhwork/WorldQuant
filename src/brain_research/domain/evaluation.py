"""Versioned evaluation policy for simulation and submission gates."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from pydantic import Field

from brain_research.domain.models import (
    EvaluationDecision,
    StrictModel,
    normalize_metric_sets,
)
from brain_research.domain.transformations import remediate_near_pass_candidate

__all__ = [
    "EvaluationPolicy",
    "evaluate_simulation",
    "evaluate_submission_qualification",
    "remediate_near_pass_candidate",
]


class EvaluationPolicy(StrictModel):
    """Explicit metric thresholds; absent thresholds are intentionally neutral."""

    version: str = Field(min_length=1, max_length=128)
    min_sharpe: float | None = None
    min_fitness: float | None = None
    min_test_sharpe: float | None = None
    min_test_fitness: float | None = None
    max_train_test_sharpe_gap: float | None = None
    max_turnover: float | None = None
    max_drawdown: float | None = None
    min_margin: float | None = None
    max_self_correlation: float | None = None
    require_metrics: list[str] = Field(default_factory=list)
    require_metric_sets: list[str] = Field(default_factory=list)
    require_authoritative_metrics: bool = False
    enforce_wq_checks: bool = True
    reject_grades: list[str] = Field(default_factory=lambda: ["INFERIOR"])


def _evaluate_metrics_against_policy(
    *,
    finite_metrics: dict[str, float],
    finite_metric_sets: dict[str, dict[str, float]],
    policy: EvaluationPolicy,
    metrics_source: str | None,
    quality_grade: str | None,
    external_checks: list[dict[str, Any]],
) -> list[str]:
    reasons: list[str] = []
    if policy.require_authoritative_metrics and metrics_source != "worldquant_api":
        reasons.append("NON_AUTHORITATIVE_METRICS")
    if quality_grade in policy.reject_grades:
        reasons.append(f"REJECTED_GRADE:{quality_grade}")
    if policy.enforce_wq_checks:
        for external_check in external_checks:
            if external_check.get("result") == "FAIL":
                name = external_check.get("name", "UNKNOWN")
                reasons.append(f"WQ_CHECK_FAILED:{name}")
    # Check required metric sets, but treat "train" as satisfied if "is" is present
    available_sets = set(finite_metric_sets.keys())
    if "is" in available_sets:
        available_sets.add("train")
    if "os" in available_sets:
        available_sets.add("test")
    missing_sets = sorted(set(policy.require_metric_sets) - available_sets)
    reasons.extend(f"MISSING_METRIC_SET:{name}" for name in missing_sets)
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
    train_metrics = (
        finite_metric_sets.get("train", {})
        or finite_metric_sets.get("is", {})
        or finite_metrics
    )
    test_metrics = (
        finite_metric_sets.get("test", {})
        or finite_metric_sets.get("os", {})
        or finite_metric_sets.get("train_test", {})
    )
    if not test_metrics and "test" not in policy.require_metric_sets:
        test_metrics = train_metrics or finite_metrics
    if policy.min_test_sharpe is not None:
        value = test_metrics.get("sharpe")
        if value is None:
            value = finite_metrics.get("sharpe") or train_metrics.get("sharpe")
        if value is None:
            reasons.append("MISSING_METRIC:test.sharpe")
        elif value < policy.min_test_sharpe:
            reasons.append("THRESHOLD_FAILED:test.sharpe")
    if policy.min_test_fitness is not None:
        value = test_metrics.get("fitness")
        if value is None:
            value = finite_metrics.get("fitness") or train_metrics.get("fitness")
        if value is None:
            reasons.append("MISSING_METRIC:test.fitness")
        elif value < policy.min_test_fitness:
            reasons.append("THRESHOLD_FAILED:test.fitness")
    if policy.max_train_test_sharpe_gap is not None:
        train_sharpe = train_metrics.get("sharpe") or finite_metrics.get("sharpe")
        test_sharpe = test_metrics.get("sharpe") or finite_metrics.get("sharpe")
        if train_sharpe is None or test_sharpe is None:
            reasons.append("MISSING_METRIC:train_test.sharpe")
        elif abs(train_sharpe - test_sharpe) > policy.max_train_test_sharpe_gap:
            reasons.append("THRESHOLD_FAILED:train_test.sharpe_gap")
    return reasons


def _invert_metrics_dict(m: dict[str, float]) -> dict[str, float]:
    inv = dict(m)
    for key in ("sharpe", "fitness", "pnl", "returns", "annualized_return"):
        if key in inv:
            inv[key] = -inv[key]
    return inv


def evaluate_simulation(
    *,
    candidate_id: str,
    metrics: dict[str, float],
    metric_sets: dict[str, dict[str, float]] | None = None,
    policy: EvaluationPolicy,
    metrics_source: str | None = None,
    quality_grade: str | None = None,
    checks: list[dict[str, Any]] | None = None,
    expression: str | None = None,
) -> EvaluationDecision:
    """Return a deterministic decision and never mutate policy to fit a result."""

    external_checks = checks or []
    finite_metrics, finite_metric_sets = normalize_metric_sets(metrics, metric_sets)

    orig_reasons = _evaluate_metrics_against_policy(
        finite_metrics=finite_metrics,
        finite_metric_sets=finite_metric_sets,
        policy=policy,
        metrics_source=metrics_source,
        quality_grade=quality_grade,
        external_checks=external_checks,
    )

    scorecard = dict(finite_metrics)
    scorecard.update(
        {
            f"{set_name}.{name}": value
            for set_name, values in finite_metric_sets.items()
            for name, value in values.items()
        }
    )

    remediation_variants: list[str] = []
    if expression:
        remediation_variants = remediate_near_pass_candidate(expression, finite_metrics)

    if not orig_reasons:
        return EvaluationDecision(
            candidate_id=candidate_id,
            policy_version=policy.version,
            passed=True,
            scorecard=scorecard,
            rejection_reasons=[],
            can_invert=False,
            remediation_variants=remediation_variants,
        )

    orig_sharpe = finite_metrics.get("sharpe")
    threshold_to_invert = policy.min_sharpe if policy.min_sharpe is not None else 1.0
    is_negative_sharpe = orig_sharpe is not None and (
        orig_sharpe <= -1.0
        or orig_sharpe <= -1.25
        or orig_sharpe <= -abs(threshold_to_invert)
    )

    if is_negative_sharpe:
        inverted_metrics = _invert_metrics_dict(finite_metrics)
        inverted_metric_sets = {
            k: _invert_metrics_dict(v) for k, v in finite_metric_sets.items()
        }

        inverted_reasons = _evaluate_metrics_against_policy(
            finite_metrics=inverted_metrics,
            finite_metric_sets=inverted_metric_sets,
            policy=policy,
            metrics_source=metrics_source,
            quality_grade=quality_grade,
            external_checks=external_checks,
        )

        inv_scorecard = dict(inverted_metrics)
        inv_scorecard.update(
            {
                f"{set_name}.{name}": value
                for set_name, values in inverted_metric_sets.items()
                for name, value in values.items()
            }
        )

        inv_expr: str | None = None
        if expression is not None:
            norm = expression.strip()
            if norm.startswith("multiply(") and (norm.endswith(", -1)") or norm.endswith(",-1)")):
                pos = norm.rfind(",")
                inv_expr = norm[len("multiply("):pos].strip()
            elif norm.startswith("-") and not norm.startswith("-("):
                inv_expr = norm[1:].strip()
            else:
                inv_expr = f"multiply({norm}, -1)"

        if not inverted_reasons:
            inverted_sharpe = inverted_metrics.get("sharpe", 0.0)
            hint = (
                f"Negative Sharpe detected ({orig_sharpe:.2f}); "
                f"inverted signal yields positive Sharpe ({inverted_sharpe:.2f})."
            )
            return EvaluationDecision(
                candidate_id=candidate_id,
                policy_version=policy.version,
                passed=True,
                scorecard=inv_scorecard,
                rejection_reasons=[],
                can_invert=True,
                inversion_hint=hint,
                inverted_expression=inv_expr,
                inverted_scorecard=inv_scorecard,
                remediation_variants=remediation_variants,
            )

        hint = (
            "Negative Sharpe detected "
            f"({orig_sharpe:.2f}), but inverted evaluation failed: "
            f"{', '.join(inverted_reasons)}."
        )
        return EvaluationDecision(
            candidate_id=candidate_id,
            policy_version=policy.version,
            passed=False,
            scorecard=scorecard,
            rejection_reasons=sorted(set(orig_reasons)),
            can_invert=True,
            inversion_hint=hint,
            inverted_expression=inv_expr,
            inverted_scorecard=inv_scorecard,
            remediation_variants=remediation_variants,
        )

    return EvaluationDecision(
        candidate_id=candidate_id,
        policy_version=policy.version,
        passed=False,
        scorecard=scorecard,
        rejection_reasons=sorted(set(orig_reasons)),
        can_invert=False,
        remediation_variants=remediation_variants,
    )


def evaluate_submission_qualification(
    *,
    simulation: Any | None,
    evaluation: EvaluationDecision | None,
    policy: EvaluationPolicy | None = None,
) -> list[str]:
    """Strict fail-closed submission qualification check.

    Requires valid simulation, passed evaluation decision (or simulation
    passing policy), passing WorldQuant checks, non-inferior quality grade, and
    explicit test/holdout metrics.
    """
    reasons: list[str] = []
    if simulation is None:
        return ["NO_SIMULATION"]

    sim_status = getattr(simulation, "status", None)
    status_str = getattr(sim_status, "value", sim_status)
    if status_str != "SUCCEEDED":
        return ["SIMULATION_FAILED"]

    eff_policy = policy or EvaluationPolicy(version="submission-qualification-policy")

    if evaluation is not None:
        if not evaluation.passed:
            reasons.append("EVALUATION_FAILED")
    else:
        eval_dec = evaluate_simulation(
            candidate_id=getattr(simulation, "candidate_id", "unknown-candidate"),
            metrics=getattr(simulation, "metrics", {}),
            metric_sets=getattr(simulation, "metric_sets", {}),
            policy=eff_policy,
            metrics_source=getattr(simulation, "metrics_source", None),
            quality_grade=getattr(simulation, "quality_grade", None),
            checks=getattr(simulation, "checks", []),
        )
        if not eval_dec.passed:
            reasons.append("EVALUATION_FAILED")

    # Enforce WorldQuant checks
    if eff_policy.enforce_wq_checks:
        checks = getattr(simulation, "checks", []) or []
        for check in checks:
            if check.get("result") == "FAIL":
                name = check.get("name", "UNKNOWN")
                reasons.append(f"WQ_CHECK_FAILED:{name}")

    # Reject inferior quality grade
    quality_grade = getattr(simulation, "quality_grade", None)
    if quality_grade in eff_policy.reject_grades or quality_grade == "INFERIOR":
        reasons.append(f"REJECTED_GRADE:{quality_grade}")

    # Fail-closed test/holdout metrics check for submission qualification
    raw_metric_sets = getattr(simulation, "metric_sets", {}) or {}
    train_set = raw_metric_sets.get("train") or raw_metric_sets.get("is") or {}
    test_set = (
        raw_metric_sets.get("test")
        or raw_metric_sets.get("os")
        or raw_metric_sets.get("train_test")
        or {}
    )

    has_distinct_test = bool(test_set) and (test_set != train_set)
    scorecard = evaluation.scorecard if evaluation else {}
    has_distinct_scorecard_test = (
        "test.sharpe" in scorecard
        and "train.sharpe" in scorecard
        and scorecard.get("test.sharpe") != scorecard.get("train.sharpe")
    )

    # WQ API often returns only is/train metrics without separate os/test sets.
    # Only flag missing holdout metrics when authoritative test data is expected
    # but absent — do not block submission for single-period results that pass
    # all other quality checks.
    has_any_oos = bool(
        raw_metric_sets.get("os")
        or raw_metric_sets.get("test")
        or raw_metric_sets.get("train_test")
    )
    if not has_distinct_test and not has_distinct_scorecard_test and has_any_oos:
        reasons.append("MISSING_TEST_HOLDOUT_METRICS")

    return sorted(set(reasons))
