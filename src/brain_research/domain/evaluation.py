"""Versioned evaluation policy for simulation and submission gates."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
from typing import Any

from pydantic import Field

from brain_research.domain.models_core import (
    EvidenceProvenance,
    FailureContext,
    FitnessMode,
    StrictModel,
    utc_now,
)
from brain_research.domain.models_execution import (
    EvaluationDecision,
    normalize_metric_sets,
)

__all__ = [
    "EvaluationPolicy",
    "ScreeningEvaluationPolicy",
    "SubperiodPerformance",
    "ComponentAttribution",
    "DiagnosticReport",
    "evaluate_simulation",
    "evaluate_submission_qualification",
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


def _integrity_reasons(
    *,
    finite_metrics: dict[str, float],
    finite_metric_sets: dict[str, dict[str, float]],
    policy: EvaluationPolicy,
    metrics_source: str | None,
    quality_grade: str | None,
    external_checks: list[dict[str, Any]],
) -> list[str]:
    """Authority, grade, platform-check and required-metric failures."""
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
    return reasons


def _at_least(value: float, threshold: float) -> bool:
    return value >= threshold


def _at_most(value: float, threshold: float) -> bool:
    return value <= threshold


# (metric name, EvaluationPolicy attribute holding the threshold, predicate that passes)
_THRESHOLD_RULES: tuple[tuple[str, str, Callable[[float, float], bool]], ...] = (
    ("sharpe", "min_sharpe", _at_least),
    ("fitness", "min_fitness", _at_least),
    ("turnover", "max_turnover", _at_most),
    ("turnover", "min_turnover", _at_least),
    ("concentration", "max_concentration", _at_most),
    ("drawdown", "max_drawdown", _at_most),
    ("margin", "min_margin", _at_least),
    ("selfCorrelation", "max_self_correlation", _at_most),
)


def _threshold_reasons(
    finite_metrics: dict[str, float], policy: EvaluationPolicy
) -> list[str]:
    """Missing or failed headline metric thresholds, in rule order."""
    reasons: list[str] = []
    for name, policy_attr, predicate in _THRESHOLD_RULES:
        threshold = getattr(policy, policy_attr)
        if threshold is None:
            continue
        value = finite_metrics.get(name)
        if value is None:
            reasons.append(f"MISSING_METRIC:{name}")
        elif not predicate(value, threshold):
            reasons.append(f"THRESHOLD_FAILED:{name}")
    return reasons


def _holdout_reasons(
    *,
    finite_metrics: dict[str, float],
    finite_metric_sets: dict[str, dict[str, float]],
    policy: EvaluationPolicy,
    explicit_holdout: bool,
) -> list[str]:
    """Test-partition thresholds and the train/test Sharpe gap."""
    reasons: list[str] = []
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
    holdout_observed = (
        explicit_holdout or "test" in policy.require_metric_sets or bool(test_metrics)
    )
    for metric, minimum in (
        ("sharpe", policy.min_test_sharpe),
        ("fitness", policy.min_test_fitness),
    ):
        if minimum is None or not holdout_observed:
            continue
        value = test_metrics.get(metric)
        if value is None:
            reasons.append(f"MISSING_METRIC:test.{metric}")
        elif value < minimum:
            reasons.append(f"THRESHOLD_FAILED:test.{metric}")
    if policy.max_train_test_sharpe_gap is not None and holdout_observed:
        train_sharpe = train_metrics.get("sharpe") or finite_metrics.get("sharpe")
        test_sharpe = test_metrics.get("sharpe") or finite_metrics.get("sharpe")
        if train_sharpe is None or test_sharpe is None:
            reasons.append("MISSING_METRIC:train_test.sharpe")
        elif abs(train_sharpe - test_sharpe) > policy.max_train_test_sharpe_gap:
            reasons.append("THRESHOLD_FAILED:train_test.sharpe_gap")
    return reasons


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
    return [
        *_integrity_reasons(
            finite_metrics=finite_metrics,
            finite_metric_sets=finite_metric_sets,
            policy=policy,
            metrics_source=metrics_source,
            quality_grade=quality_grade,
            external_checks=external_checks,
        ),
        *_threshold_reasons(finite_metrics, policy),
        *_holdout_reasons(
            finite_metrics=finite_metrics,
            finite_metric_sets=finite_metric_sets,
            policy=policy,
            explicit_holdout=explicit_holdout,
        ),
    ]


def _invert_metrics_dict(m: dict[str, float]) -> dict[str, float]:
    inv = dict(m)
    for key in ("sharpe", "fitness", "pnl", "returns", "annualized_return"):
        if key in inv:
            inv[key] = -inv[key]
    return inv


class _SimulationEvaluation:
    """Method-object form of `evaluate_simulation`: locals become attributes, phases become methods."""

    def __init__(
        self,
        candidate_id: str,
        metrics: dict[str, float],
        metric_sets: dict[str, dict[str, float]] | None,
        policy: EvaluationPolicy,
        metrics_source: str | None,
        quality_grade: str | None,
        checks: list[dict[str, Any]] | None,
        expression: str | None,
        provenance: EvidenceProvenance | None,
        fitness_mode: FitnessMode | None,
        train_dataset_id: str | None,
        test_dataset_id: str | None,
        holdout_is_derived: bool,
        activity_status: str | None,
        activity_reason: str | None,
        concentration: float | None,
        concentration_denominator: int | None,
        motif_fingerprint: str | None,
        motif_attempts: int | None,
        motif_peak_metric: float | None,
    ) -> None:
        self.candidate_id = candidate_id
        self.metrics = metrics
        self.metric_sets = metric_sets
        self.policy = policy
        self.metrics_source = metrics_source
        self.quality_grade = quality_grade
        self.checks = checks
        self.expression = expression
        self.provenance = provenance
        self.fitness_mode = fitness_mode
        self.train_dataset_id = train_dataset_id
        self.test_dataset_id = test_dataset_id
        self.holdout_is_derived = holdout_is_derived
        self.activity_status = activity_status
        self.activity_reason = activity_reason
        self.concentration = concentration
        self.concentration_denominator = concentration_denominator
        self.motif_fingerprint = motif_fingerprint
        self.motif_attempts = motif_attempts
        self.motif_peak_metric = motif_peak_metric

    def run(self) -> EvaluationDecision:
        self._normalize_metric_sets()

        early = self._decide_when_clean()
        if early is not None:
            return early

        self.orig_sharpe = self.finite_metrics.get("sharpe")
        self.threshold_to_invert = (
            self.policy.min_sharpe if self.policy.min_sharpe is not None else 1.0
        )
        self.is_negative_sharpe = self.orig_sharpe is not None and (
            self.orig_sharpe <= -1.0
            or self.orig_sharpe <= -1.25
            or self.orig_sharpe <= -abs(self.threshold_to_invert)
        )

        if self.is_negative_sharpe and self.policy.allow_auto_inversion:
            self._evaluate_inverted_signal()

            early = self._decide_inverted_pass()
            if early is not None:
                return early

            return self._decide_inversion_failed()

        return EvaluationDecision(
            candidate_id=self.candidate_id,
            policy_version=self.policy.version,
            passed=False,
            scorecard=self.scorecard,
            metric_sets=self.finite_metric_sets,
            provenance=self.provenance
            or (
                EvidenceProvenance.AUTHORITATIVE
                if self.metrics_source == "worldquant_api"
                else EvidenceProvenance.UNKNOWN
            ),
            metrics_source=self.metrics_source or "unknown",
            fitness_mode=self.fitness_mode
            or (
                FitnessMode.EMPIRICAL
                if (
                    self.provenance == EvidenceProvenance.AUTHORITATIVE
                    or self.metrics_source == "worldquant_api"
                )
                else FitnessMode.UNKNOWN
            ),
            train_dataset_id=self.train_dataset_id,
            test_dataset_id=self.test_dataset_id,
            rejection_reasons=sorted(set(self.orig_reasons)),
            can_invert=False,
            remediation_variants=self.remediation_variants,
            activity_status=self.activity_status,
            activity_reason=self.activity_reason,
            concentration=self.concentration,
            concentration_denominator=self.concentration_denominator,
            motif_fingerprint=self.motif_fingerprint,
            motif_attempts=self.motif_attempts,
            motif_peak_metric=self.motif_peak_metric,
            failure_context=self.failure_context,
        )

    def _normalize_metric_sets(self) -> None:
        """Normalize metric sets, derive the holdout and list policy failures."""
        self.external_checks = self.checks or []
        self.explicit_holdout = bool(
            isinstance(self.metric_sets, dict)
            and (self.metric_sets.get("test") or self.metric_sets.get("os"))
        )
        self.finite_metrics, self.finite_metric_sets = normalize_metric_sets(
            self.metrics, self.metric_sets
        )
        if self.holdout_is_derived:
            # Keep the in-sample compatibility view for diagnostics, but never let
            # a mirrored partition become an eligible holdout in policy evaluation.
            self.finite_metric_sets.pop("test", None)
            self.finite_metric_sets.pop("os", None)
            self.finite_metric_sets.pop("train_test", None)
            self.explicit_holdout = False
        if not self.explicit_holdout and "test" not in self.policy.require_metric_sets:
            # normalize_metric_sets keeps legacy fixture shape for exploration-only callers.
            self.finite_metric_sets.pop("test", None)
            self.finite_metric_sets.pop("os", None)
            self.finite_metric_sets.pop("train_test", None)

        self.orig_reasons = _evaluate_metrics_against_policy(
            finite_metrics=self.finite_metrics,
            finite_metric_sets=self.finite_metric_sets,
            policy=self.policy,
            metrics_source=self.metrics_source,
            quality_grade=self.quality_grade,
            external_checks=self.external_checks,
            explicit_holdout=self.explicit_holdout,
        )
        if self.holdout_is_derived and (
            "test" in self.policy.require_metric_sets
            or self.policy.min_test_sharpe is not None
            or self.policy.min_test_fitness is not None
            or self.policy.max_train_test_sharpe_gap is not None
        ):
            self.orig_reasons.append("MISSING_AUTHORITATIVE_DISTINCT_HOLDOUT")
        if self.activity_status in {"NO_ACTIVITY", "FAILED", "UNKNOWN"}:
            self.orig_reasons.append(self.activity_status)

        self.scorecard = dict(self.finite_metrics)
        self.scorecard.update(
            {
                f"{set_name}.{name}": value
                for set_name, values in self.finite_metric_sets.items()
                for name, value in values.items()
            }
        )

    def _decide_when_clean(self) -> EvaluationDecision | None:
        """Return an accepting decision when no policy reason remains."""
        self.remediation_variants: list[str] = []
        self.failure_context = FailureContext(
            candidate_id=self.candidate_id,
            failure_code=self.orig_reasons[0] if self.orig_reasons else None,
            observed_metrics=self.finite_metrics,
            active_policy_thresholds={
                name: threshold
                for name, threshold in {
                    "sharpe": self.policy.min_sharpe,
                    "fitness": self.policy.min_fitness,
                    "turnover": self.policy.max_turnover,
                    "concentration": self.policy.max_concentration,
                }.items()
                if threshold is not None
            },
            signed_deltas={
                name: self.finite_metrics[name] - threshold
                for name, threshold in {
                    "sharpe": self.policy.min_sharpe,
                    "fitness": self.policy.min_fitness,
                    "turnover": self.policy.max_turnover,
                    "concentration": self.policy.max_concentration,
                }.items()
                if threshold is not None and name in self.finite_metrics
            },
            quality_flags=("METRICS_EXTRACTION_SUSPECT",)
            if self.quality_grade == "metrics_extraction_suspect"
            else (),
        )
        if self.expression:
            self.remediation_variants = []

        if not self.orig_reasons:
            return EvaluationDecision(
                candidate_id=self.candidate_id,
                policy_version=self.policy.version,
                passed=True,
                scorecard=self.scorecard,
                metric_sets=self.finite_metric_sets,
                provenance=self.provenance
                or (
                    EvidenceProvenance.AUTHORITATIVE
                    if self.metrics_source == "worldquant_api"
                    else EvidenceProvenance.UNKNOWN
                ),
                metrics_source=self.metrics_source or "unknown",
                fitness_mode=self.fitness_mode
                or (
                    FitnessMode.EMPIRICAL
                    if (
                        self.provenance == EvidenceProvenance.AUTHORITATIVE
                        or self.metrics_source == "worldquant_api"
                    )
                    else FitnessMode.UNKNOWN
                ),
                train_dataset_id=self.train_dataset_id,
                test_dataset_id=self.test_dataset_id,
                rejection_reasons=[],
                can_invert=False,
                remediation_variants=self.remediation_variants,
                activity_status=self.activity_status,
                activity_reason=self.activity_reason,
                concentration=self.concentration,
                concentration_denominator=self.concentration_denominator,
                motif_fingerprint=self.motif_fingerprint,
                motif_attempts=self.motif_attempts,
                motif_peak_metric=self.motif_peak_metric,
            )
        return None

    def _evaluate_inverted_signal(self) -> None:
        """Evaluate the sign-inverted metrics against the same policy."""
        self.inverted_metrics = _invert_metrics_dict(self.finite_metrics)
        self.inverted_metric_sets = {
            k: _invert_metrics_dict(v) for k, v in self.finite_metric_sets.items()
        }

        self.inverted_reasons = _evaluate_metrics_against_policy(
            finite_metrics=self.inverted_metrics,
            finite_metric_sets=self.inverted_metric_sets,
            policy=self.policy,
            metrics_source=self.metrics_source,
            quality_grade=self.quality_grade,
            external_checks=self.external_checks,
            explicit_holdout=self.explicit_holdout,
        )
        if self.holdout_is_derived and (
            "test" in self.policy.require_metric_sets
            or self.policy.min_test_sharpe is not None
            or self.policy.min_test_fitness is not None
            or self.policy.max_train_test_sharpe_gap is not None
        ):
            self.inverted_reasons.append("MISSING_AUTHORITATIVE_DISTINCT_HOLDOUT")

        self.inv_scorecard = dict(self.inverted_metrics)
        self.inv_scorecard.update(
            {
                f"{set_name}.{name}": value
                for set_name, values in self.inverted_metric_sets.items()
                for name, value in values.items()
            }
        )

        self.inv_expr: str | None = None
        if self.expression:
            self.clean_expr = self.expression.strip()
            if self.clean_expr.startswith("multiply(") and self.clean_expr.endswith(
                ", -1)"
            ):
                self.inv_expr = self.clean_expr[
                    len("multiply(") : -len(", -1)")
                ].strip()
            elif self.clean_expr.startswith("multiply(") and self.clean_expr.endswith(
                ",-1)"
            ):
                self.inv_expr = self.clean_expr[len("multiply(") : -len(",-1)")].strip()
            else:
                self.inv_expr = f"multiply({self.clean_expr}, -1)"

    def _decide_inverted_pass(self) -> EvaluationDecision | None:
        """Return the inversion decision when the inverted signal passes policy."""
        if not self.inverted_reasons:
            self.inverted_sharpe = self.inverted_metrics.get("sharpe", 0.0)
            self.hint = (
                f"Negative Sharpe detected ({self.orig_sharpe:.2f}); "
                f"inverted signal yields positive Sharpe ({self.inverted_sharpe:.2f})."
            )
            return EvaluationDecision(
                candidate_id=self.candidate_id,
                policy_version=self.policy.version,
                passed=True,
                scorecard=self.inv_scorecard,
                metric_sets=self.inverted_metric_sets,
                provenance=self.provenance
                or (
                    EvidenceProvenance.AUTHORITATIVE
                    if self.metrics_source == "worldquant_api"
                    else EvidenceProvenance.UNKNOWN
                ),
                metrics_source=self.metrics_source or "unknown",
                fitness_mode=self.fitness_mode
                or (
                    FitnessMode.EMPIRICAL
                    if (
                        self.provenance == EvidenceProvenance.AUTHORITATIVE
                        or self.metrics_source == "worldquant_api"
                    )
                    else FitnessMode.UNKNOWN
                ),
                train_dataset_id=self.train_dataset_id,
                test_dataset_id=self.test_dataset_id,
                rejection_reasons=[],
                can_invert=True,
                inversion_hint=self.hint,
                inverted_expression=self.inv_expr,
                inverted_scorecard=self.inv_scorecard,
                remediation_variants=self.remediation_variants,
            )
        return None

    def _decide_inversion_failed(self) -> EvaluationDecision:
        """Return the rejection when the inverted signal also fails policy."""
        self.hint = (
            "Negative Sharpe detected "
            f"({self.orig_sharpe:.2f}), but inverted evaluation failed: "
            f"{', '.join(self.inverted_reasons)}."
        )
        return EvaluationDecision(
            candidate_id=self.candidate_id,
            policy_version=self.policy.version,
            passed=False,
            scorecard=self.scorecard,
            metric_sets=self.finite_metric_sets,
            provenance=self.provenance
            or (
                EvidenceProvenance.AUTHORITATIVE
                if self.metrics_source == "worldquant_api"
                else EvidenceProvenance.UNKNOWN
            ),
            metrics_source=self.metrics_source or "unknown",
            fitness_mode=self.fitness_mode
            or (
                FitnessMode.EMPIRICAL
                if (
                    self.provenance == EvidenceProvenance.AUTHORITATIVE
                    or self.metrics_source == "worldquant_api"
                )
                else FitnessMode.UNKNOWN
            ),
            train_dataset_id=self.train_dataset_id,
            test_dataset_id=self.test_dataset_id,
            rejection_reasons=sorted(set(self.orig_reasons)),
            can_invert=True,
            inversion_hint=self.hint,
            inverted_expression=self.inv_expr,
            inverted_scorecard=self.inv_scorecard,
            remediation_variants=self.remediation_variants,
            failure_context=self.failure_context,
        )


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
    return _SimulationEvaluation(
        candidate_id=candidate_id,
        metrics=metrics,
        metric_sets=metric_sets,
        policy=policy,
        metrics_source=metrics_source,
        quality_grade=quality_grade,
        checks=checks,
        expression=expression,
        provenance=provenance,
        fitness_mode=fitness_mode,
        train_dataset_id=train_dataset_id,
        test_dataset_id=test_dataset_id,
        holdout_is_derived=holdout_is_derived,
        activity_status=activity_status,
        activity_reason=activity_reason,
        concentration=concentration,
        concentration_denominator=concentration_denominator,
        motif_fingerprint=motif_fingerprint,
        motif_attempts=motif_attempts,
        motif_peak_metric=motif_peak_metric,
    ).run()


def _authoritative_holdout_reasons(
    simulation: Any, holdout_is_derived: bool, strict_holdout: bool
) -> list[str]:
    """Provenance and dataset-identity failures of the simulation's holdout."""
    reasons: list[str] = []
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
    return reasons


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
    reasons.extend(
        _authoritative_holdout_reasons(simulation, holdout_is_derived, strict_holdout)
    )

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
    elif holdout_is_derived or (
        not has_distinct_test and not has_distinct_scorecard_test
    ):
        reasons.append("MISSING_TEST_HOLDOUT_METRICS")

    return sorted(set(reasons))
