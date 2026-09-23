"""Versioned evaluation policy for simulation and submission gates."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
from typing import Any

from pydantic import Field

from brain_research.domain.models import (
    EvaluationDecision,
    EvidenceProvenance,
    FailureContext,
    FitnessMode,
    StrictModel,
    normalize_metric_sets,
    utc_now,
)
from brain_research.domain.transformations import remediate_near_pass_candidate

__all__ = [
    "EvaluationPolicy",
    "ScreeningEvaluationPolicy",
    "SubperiodPerformance",
    "ComponentAttribution",
    "DiagnosticReport",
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
    min_turnover: float | None = None
    max_drawdown: float | None = None
    min_margin: float | None = None
    max_self_correlation: float | None = None
    max_concentration: float | None = None
    require_metrics: list[str] = Field(default_factory=list)
    require_metric_sets: list[str] = Field(default_factory=list)
    require_authoritative_metrics: bool = False
    # Direction remediation is opt-in; negative Sharpe alone is not evidence.
    allow_auto_inversion: bool = False
    enforce_wq_checks: bool = True
    reject_grades: list[str] = Field(default_factory=lambda: ["INFERIOR"])


class ScreeningEvaluationPolicy(EvaluationPolicy):
    """Relaxed evaluation policy for Stage 1 screening (Fast Test).

    Screening phase filters out clear junk alphas (e.g. Sharpe < 0.8 or Turnover > 0.9)
    while being more permissive to avoid false negatives on promising candidates.
    """

    version: str = Field(default="v1-screening", min_length=1, max_length=128)
    min_sharpe: float | None = 0.8
    max_turnover: float | None = 0.9
    reject_grades: list[str] = Field(default_factory=list)


class SubperiodPerformance(StrictModel):
    """Sub-period cycle stability metrics (yearly stats, decay rate, spike detection)."""

    yearly_sharpe: dict[str, float] = Field(default_factory=dict)
    positive_years_ratio: float = 0.0
    prior_sharpe: float = 0.0
    recent_sharpe: float = 0.0
    decay_rate: float = 0.0
    stability_flag: str = "STATIONARY_SIGNAL"
    details: str = ""
    monthly_pnl: list[float] = Field(default_factory=list)


class ComponentAttribution(StrictModel):
    """Attribution and role classification for a decomposed sub-expression."""

    component_expression: str
    role: str = "Core Alpha Driver"
    turnover_contribution: float = 0.0
    sharpe_contribution: float = 0.0
    is_fault_culprit: bool = False
    fault_reason: str | None = None
    actionable_prescription: str | None = None


class DiagnosticReport(StrictModel):
    """Micro-quantitative diagnostic report attributing failure and cycle stability."""

    candidate_id: str
    expression: str
    sub_components: list[str] = Field(default_factory=list)
    component_attributions: list[ComponentAttribution] = Field(default_factory=list)
    subperiod_performance: SubperiodPerformance | None = None
    fault_culprit: str | None = None
    fault_reason: str | None = None
    root_cause_attribution: str = ""
    stability_flag: str = "STATIONARY_SIGNAL"
    stability_summary: str = ""
    actionable_prescription: str = ""
    formatted_report: str = ""
    created_at: datetime = Field(default_factory=utc_now)

    def model_post_init(self, __context: Any) -> None:
        if not self.formatted_report:
            object.__setattr__(self, "formatted_report", self.format_markdown())

    def format_markdown(self) -> str:
        lines = [
            "QUANTITATIVE DIAGNOSTIC REPORT:",
            f"- Root-cause attribution: {self.root_cause_attribution or 'None detected.'}",
            f"- Stability flag: {self.stability_flag}"
            + (f" ({self.stability_summary})" if self.stability_summary else ""),
            f"- Actionable prescription: {self.actionable_prescription or 'None required.'}",
        ]
        return "\n".join(lines)


def _evaluate_metrics_against_policy(
    *,
    finite_metrics: dict[str, float],
    finite_metric_sets: dict[str, dict[str, float]],
    policy: EvaluationPolicy,
    metrics_source: str | None,
    quality_grade: str | None,
    external_checks: list[dict[str, Any]],
    explicit_holdout: bool = True,
) -> list[str]:
    reasons: list[str] = []
    if policy.require_authoritative_metrics and metrics_source != "worldquant_api":
        reasons.append("NON_AUTHORITATIVE_METRICS")
    if quality_grade in policy.reject_grades:
        reasons.append(f"REJECTED_GRADE:{quality_grade}")
    if quality_grade == "metrics_extraction_suspect":
        reasons.append("METRICS_EXTRACTION_SUSPECT")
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
        "turnover", policy.min_turnover, lambda value, threshold: value >= threshold
    )
    check_threshold(
        "concentration", policy.max_concentration, lambda value, threshold: value <= threshold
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
    # Never treat train/top-level metrics as empirical holdout evidence.
    # Compatibility normalization may expose a derived test view, but policy
    # thresholds must still observe only an explicit test/os partition.
    if policy.min_test_sharpe is not None and (explicit_holdout or "test" in policy.require_metric_sets or bool(test_metrics)):
        value = test_metrics.get("sharpe")
        if value is None:
            reasons.append("MISSING_METRIC:test.sharpe")
        elif value < policy.min_test_sharpe:
            reasons.append("THRESHOLD_FAILED:test.sharpe")
    if policy.min_test_fitness is not None and (explicit_holdout or "test" in policy.require_metric_sets or bool(test_metrics)):
        value = test_metrics.get("fitness")
        if value is None:
            reasons.append("MISSING_METRIC:test.fitness")
        elif value < policy.min_test_fitness:
            reasons.append("THRESHOLD_FAILED:test.fitness")
    if policy.max_train_test_sharpe_gap is not None and (explicit_holdout or "test" in policy.require_metric_sets or bool(test_metrics)):
        train_sharpe = train_metrics.get("sharpe") or finite_metrics.get("sharpe")
        test_sharpe = test_metrics.get("sharpe") or finite_metrics.get("sharpe")
        if train_sharpe is None or test_sharpe is None:
            reasons.append("MISSING_METRIC:train_test.sharpe")
        elif abs(train_sharpe - test_sharpe) > policy.max_train_test_sharpe_gap:
            reasons.append("THRESHOLD_FAILED:train_test.sharpe_gap")
    return reasons


def invert_fastexpr_ast(expression: str) -> str:
    """Mathematically invert a FASTEXPR expression to flip its signal polarity."""
    if not expression or not expression.strip():
        return expression

    expr = expression.strip()

    # 1. Direct inverse removal: multiply(X, -1) -> X or multiply(-1, X) -> X
    if expr.startswith("multiply(") and expr.endswith(")"):
        inner = expr[len("multiply("):-1].strip()
        if inner.endswith(", -1") or inner.endswith(",-1") or inner.endswith(", -1.0") or inner.endswith(",-1.0"):
            idx = inner.rfind(",")
            return inner[:idx].strip()
        if inner.startswith("-1,") or inner.startswith("-1 ,") or inner.startswith("-1.0,") or inner.startswith("-1.0 ,"):
            idx = inner.find(",")
            return inner[idx + 1:].strip()

    # 2. Leading negative sign: -X -> X
    if expr.startswith("-") and not expr.startswith("-("):
        return expr[1:].strip()

    # 3. Transparent wrappers where inversion can be pushed to inner core
    for wrapper in ("group_neutralize", "group_scale", "ts_decay_linear"):
        if expr.startswith(f"{wrapper}(") and expr.endswith(")"):
            inner = expr[len(wrapper) + 1:-1].strip()
            depth = 0
            split_idx = -1
            for i, c in enumerate(inner):
                if c == "(":
                    depth += 1
                elif c == ")":
                    depth -= 1
                elif c == "," and depth == 0:
                    split_idx = i
                    break
            if split_idx != -1:
                first_arg = inner[:split_idx].strip()
                rest_args = inner[split_idx + 1:].strip()
                inv_first = invert_fastexpr_ast(first_arg)
                return f"{wrapper}({inv_first}, {rest_args})"

    # 4. subtract(A, B) -> subtract(B, A)
    if expr.startswith("subtract(") and expr.endswith(")"):
        inner = expr[len("subtract("):-1].strip()
        depth = 0
        split_idx = -1
        for i, c in enumerate(inner):
            if c == "(":
                depth += 1
            elif c == ")":
                depth -= 1
            elif c == "," and depth == 0:
                split_idx = i
                break
        if split_idx != -1:
            arg_a = inner[:split_idx].strip()
            arg_b = inner[split_idx + 1:].strip()
            return f"subtract({arg_b}, {arg_a})"

    # 5. rank(E) -> subtract(1, rank(E))
    if expr.startswith("rank(") and expr.endswith(")"):
        return f"subtract(1, {expr})"

    # 6. Fallback: multiply(E, -1)
    return f"multiply({expr}, -1)"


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
    provenance: EvidenceProvenance | None = None,
    fitness_mode: FitnessMode | None = None,
    train_dataset_id: str | None = None,
    test_dataset_id: str | None = None,
    holdout_is_derived: bool = False,
    activity_status: str | None = None,
    activity_reason: str | None = None,
    concentration: float | None = None,
    concentration_denominator: int | None = None,
    motif_fingerprint: str | None = None,
    motif_attempts: int | None = None,
    motif_peak_metric: float | None = None,
) -> EvaluationDecision:
    """Return a deterministic decision and never mutate policy to fit a result."""

    external_checks = checks or []
    explicit_holdout = bool(
        isinstance(metric_sets, dict)
        and (metric_sets.get("test") or metric_sets.get("os"))
    )
    finite_metrics, finite_metric_sets = normalize_metric_sets(metrics, metric_sets)
    if holdout_is_derived:
        # Keep the in-sample compatibility view for diagnostics, but never let
        # a mirrored partition become an eligible holdout in policy evaluation.
        finite_metric_sets.pop("test", None)
        finite_metric_sets.pop("os", None)
        finite_metric_sets.pop("train_test", None)
        explicit_holdout = False
    if not explicit_holdout and "test" not in policy.require_metric_sets:
        # normalize_metric_sets keeps legacy fixture shape for exploration-only callers.
        finite_metric_sets.pop("test", None)
        finite_metric_sets.pop("os", None)
        finite_metric_sets.pop("train_test", None)

    orig_reasons = _evaluate_metrics_against_policy(
        finite_metrics=finite_metrics,
        finite_metric_sets=finite_metric_sets,
        policy=policy,
        metrics_source=metrics_source,
        quality_grade=quality_grade,
        external_checks=external_checks,
        explicit_holdout=explicit_holdout,
    )
    if holdout_is_derived and (
        "test" in policy.require_metric_sets
        or policy.min_test_sharpe is not None
        or policy.min_test_fitness is not None
        or policy.max_train_test_sharpe_gap is not None
    ):
        orig_reasons.append("MISSING_AUTHORITATIVE_DISTINCT_HOLDOUT")
    if activity_status in {"NO_ACTIVITY", "FAILED", "UNKNOWN"}:
        orig_reasons.append(activity_status)

    scorecard = dict(finite_metrics)
    scorecard.update(
        {
            f"{set_name}.{name}": value
            for set_name, values in finite_metric_sets.items()
            for name, value in values.items()
        }
    )

    remediation_variants: list[str] = []
    failure_context = FailureContext(
        candidate_id=candidate_id,
        failure_code=orig_reasons[0] if orig_reasons else None,
        observed_metrics=finite_metrics,
        active_policy_thresholds={
            name: threshold for name, threshold in {
                "sharpe": policy.min_sharpe,
                "fitness": policy.min_fitness,
                "turnover": policy.max_turnover,
                "concentration": policy.max_concentration,
            }.items() if threshold is not None
        },
        signed_deltas={
            name: finite_metrics[name] - threshold
            for name, threshold in {
                "sharpe": policy.min_sharpe,
                "fitness": policy.min_fitness,
                "turnover": policy.max_turnover,
                "concentration": policy.max_concentration,
            }.items() if threshold is not None and name in finite_metrics
        },
        quality_flags=("METRICS_EXTRACTION_SUSPECT",) if quality_grade == "metrics_extraction_suspect" else (),
    )
    if expression:
        remediation_variants = []

    if not orig_reasons:
        return EvaluationDecision(
            candidate_id=candidate_id,
            policy_version=policy.version,
            passed=True,
            scorecard=scorecard,
            metric_sets=finite_metric_sets,
            provenance=provenance or (EvidenceProvenance.AUTHORITATIVE if metrics_source == "worldquant_api" else EvidenceProvenance.UNKNOWN),
            metrics_source=metrics_source or "unknown",
            fitness_mode=fitness_mode or (FitnessMode.EMPIRICAL if (provenance == EvidenceProvenance.AUTHORITATIVE or metrics_source == "worldquant_api") else FitnessMode.UNKNOWN),
            train_dataset_id=train_dataset_id,
            test_dataset_id=test_dataset_id,
            rejection_reasons=[],
            can_invert=False,
            remediation_variants=remediation_variants,
            activity_status=activity_status,
            activity_reason=activity_reason,
            concentration=concentration,
            concentration_denominator=concentration_denominator,
            motif_fingerprint=motif_fingerprint,
            motif_attempts=motif_attempts,
            motif_peak_metric=motif_peak_metric,
        )

    orig_sharpe = finite_metrics.get("sharpe")
    threshold_to_invert = policy.min_sharpe if policy.min_sharpe is not None else 1.0
    is_negative_sharpe = orig_sharpe is not None and (
        orig_sharpe <= -1.0
        or orig_sharpe <= -1.25
        or orig_sharpe <= -abs(threshold_to_invert)
    )

    if is_negative_sharpe and policy.allow_auto_inversion:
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
            explicit_holdout=explicit_holdout,
        )
        if holdout_is_derived and (
            "test" in policy.require_metric_sets
            or policy.min_test_sharpe is not None
            or policy.min_test_fitness is not None
            or policy.max_train_test_sharpe_gap is not None
        ):
            inverted_reasons.append("MISSING_AUTHORITATIVE_DISTINCT_HOLDOUT")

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
            inv_expr = invert_fastexpr_ast(expression)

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
                metric_sets=inverted_metric_sets,
                provenance=provenance or (EvidenceProvenance.AUTHORITATIVE if metrics_source == "worldquant_api" else EvidenceProvenance.UNKNOWN),
                metrics_source=metrics_source or "unknown",
                fitness_mode=fitness_mode or (FitnessMode.EMPIRICAL if (provenance == EvidenceProvenance.AUTHORITATIVE or metrics_source == "worldquant_api") else FitnessMode.UNKNOWN),
                train_dataset_id=train_dataset_id,
                test_dataset_id=test_dataset_id,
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
            metric_sets=finite_metric_sets,
            provenance=provenance or (EvidenceProvenance.AUTHORITATIVE if metrics_source == "worldquant_api" else EvidenceProvenance.UNKNOWN),
            metrics_source=metrics_source or "unknown",
            fitness_mode=fitness_mode or (FitnessMode.EMPIRICAL if (provenance == EvidenceProvenance.AUTHORITATIVE or metrics_source == "worldquant_api") else FitnessMode.UNKNOWN),
            train_dataset_id=train_dataset_id,
            test_dataset_id=test_dataset_id,
            rejection_reasons=sorted(set(orig_reasons)),
            can_invert=True,
            inversion_hint=hint,
            inverted_expression=inv_expr,
            inverted_scorecard=inv_scorecard,
            remediation_variants=remediation_variants,
            failure_context=failure_context,
        )

    return EvaluationDecision(
        candidate_id=candidate_id,
        policy_version=policy.version,
        passed=False,
        scorecard=scorecard,
        metric_sets=finite_metric_sets,
        provenance=provenance or (EvidenceProvenance.AUTHORITATIVE if metrics_source == "worldquant_api" else EvidenceProvenance.UNKNOWN),
        metrics_source=metrics_source or "unknown",
        fitness_mode=fitness_mode or (FitnessMode.EMPIRICAL if (provenance == EvidenceProvenance.AUTHORITATIVE or metrics_source == "worldquant_api") else FitnessMode.UNKNOWN),
        train_dataset_id=train_dataset_id,
        test_dataset_id=test_dataset_id,
        rejection_reasons=sorted(set(orig_reasons)),
        can_invert=False,
        remediation_variants=remediation_variants,
        activity_status=activity_status,
        activity_reason=activity_reason,
        concentration=concentration,
        concentration_denominator=concentration_denominator,
        motif_fingerprint=motif_fingerprint,
        motif_attempts=motif_attempts,
        motif_peak_metric=motif_peak_metric,
        failure_context=failure_context,
    )


def evaluate_submission_qualification(
    *,
    simulation: Any | None,
    evaluation: EvaluationDecision | None,
    policy: EvaluationPolicy | None = None,
    strict_holdout: bool = False,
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
            provenance=getattr(simulation, "provenance", None),
            fitness_mode=getattr(simulation, "fitness_mode", None),
            train_dataset_id=getattr(simulation, "train_dataset_id", None),
            test_dataset_id=getattr(simulation, "test_dataset_id", None),
            holdout_is_derived=bool(getattr(simulation, "holdout_is_derived", False)),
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

    # Strict submission mode requires explicit authoritative provenance and holdout.
    holdout_is_derived = bool(getattr(simulation, "holdout_is_derived", False))
    if holdout_is_derived:
        reasons.append("MISSING_AUTHORITATIVE_DISTINCT_HOLDOUT")
    if strict_holdout:
        if getattr(simulation, "metrics_source", None) != "worldquant_api":
            reasons.append("NON_AUTHORITATIVE_METRICS")
        if getattr(simulation, "provenance", None) != EvidenceProvenance.AUTHORITATIVE:
            reasons.append("NON_AUTHORITATIVE_PROVENANCE")
        if getattr(simulation, "fitness_mode", None) != FitnessMode.EMPIRICAL:
            reasons.append("NON_EMPIRICAL_FITNESS")
        train_id = getattr(simulation, "train_dataset_id", None)
        test_id = getattr(simulation, "test_dataset_id", None)
        if not train_id or not test_id or train_id == test_id:
            reasons.append("MISSING_AUTHORITATIVE_DISTINCT_HOLDOUT")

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

    # A derived compatibility view is never sufficient for submission.
    if strict_holdout:
        if holdout_is_derived or not has_distinct_test:
            reasons.append("MISSING_AUTHORITATIVE_DISTINCT_HOLDOUT")
    elif holdout_is_derived or (not has_distinct_test and not has_distinct_scorecard_test):
        reasons.append("MISSING_TEST_HOLDOUT_METRICS")

    return sorted(set(reasons))
