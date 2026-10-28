"""Shared helpers for the evaluation_nodes split modules."""

from __future__ import annotations

import logging
from typing import Any

from brain_research.application.alpha_pass_report import sibling_support
from brain_research.domain.models_core import ExternalOperationStatus
from brain_research.domain.models_execution import SimulationResult
from brain_research.domain.policy_thresholds import resolve_policy_thresholds
from brain_research.domain.run_state import (
    GraphStateModel,
    make_failure_context,
)

logger = logging.getLogger(__name__)


def compute_candidate_composite_score(
    metrics: dict[str, Any],
    checks: list[dict[str, Any]] | None = None,
    passed: bool = False,
) -> float:
    """Compute a multi-objective composite score for selecting the best candidate in a batch.

    Prioritizes:
    - High Sharpe (40% weight, bounded)
    - High Fitness (30% weight, bounded)
    - Positive Margin (15% weight, up to 50 bps)
    - Low Turnover (penalty for turnover > 50%, severe penalty above policy max_turnover)
    - Passed checks bonus (10.0 for passing all platform gates)
    - PnL bonus for profitable signals
    """
    try:
        sharpe = float(metrics.get("sharpe", 0.0) or 0.0)
    except ValueError, TypeError:
        sharpe = 0.0
    try:
        fitness = float(metrics.get("fitness", 0.0) or 0.0)
    except ValueError, TypeError:
        fitness = 0.0
    try:
        turnover = float(metrics.get("turnover", 0.5) or 0.5)
    except ValueError, TypeError:
        turnover = 0.5
    try:
        margin = float(metrics.get("margin", 0.0) or 0.0)
    except ValueError, TypeError:
        margin = 0.0
    try:
        pnl = float(metrics.get("pnl", 0.0) or 0.0)
    except ValueError, TypeError:
        pnl = 0.0

    sharpe_score = max(-3.0, min(sharpe, 5.0)) * 0.40
    fitness_score = max(-2.0, min(fitness, 5.0)) * 0.30
    margin_score = min(max(0.0, margin * 200.0), 1.0) * 0.15

    # Turnover penalty: penalize turnover > 50%, severe penalty above the policy limit
    max_turnover = resolve_policy_thresholds().max_turnover
    turnover_penalty = 0.0
    if turnover > max_turnover:
        turnover_penalty = (turnover - max_turnover) * 1.5 + 0.10
    elif turnover > 0.50:
        turnover_penalty = (turnover - 0.50) * 0.50

    failed_checks = [
        c
        for c in (checks or [])
        if isinstance(c, dict)
        and str(c.get("result", "")).upper() in ("FAIL", "FAILED")
    ]
    check_penalty = len(failed_checks) * 0.20
    pass_bonus = 10.0 if passed else 0.0
    pnl_bonus = 0.5 if pnl > 1000000.0 else (0.2 if pnl > 0 else 0.0)

    return (
        pass_bonus
        + sharpe_score
        + fitness_score
        + margin_score
        + pnl_bonus
        - turnover_penalty
        - check_penalty
    )


def _feedback_thresholds(
    policy: Any, metrics: dict[str, float]
) -> tuple[Any, Any, Any, Any]:
    """Resolve feedback thresholds from the policy, falling back to metric hints."""
    min_sharpe = getattr(policy, "min_sharpe", None) if policy else None
    min_fitness = getattr(policy, "min_fitness", None) if policy else None
    max_turnover = getattr(policy, "max_turnover", None) if policy else None
    max_concentration = getattr(policy, "max_concentration", None) if policy else None

    if isinstance(policy, dict):
        min_sharpe = policy.get("min_sharpe", min_sharpe)
        min_fitness = policy.get("min_fitness", min_fitness)
        max_turnover = policy.get("max_turnover", max_turnover)
        max_concentration = policy.get("max_concentration", max_concentration)

    if min_sharpe is None:
        min_sharpe = metrics.get("min_sharpe", metrics.get("target_sharpe"))
    if min_fitness is None:
        min_fitness = metrics.get("min_fitness")
    if max_turnover is None:
        max_turnover = metrics.get("max_turnover")
    return min_sharpe, min_fitness, max_turnover, max_concentration


def _concentration_message(metrics: dict[str, float], pnl_val: float) -> str:
    """Describe observed weight concentration without prescribing a remedy."""
    long_cnt = (
        metrics.get("long_count")
        if metrics.get("long_count") is not None
        else metrics.get("longCount")
    )
    short_cnt = (
        metrics.get("short_count")
        if metrics.get("short_count") is not None
        else metrics.get("shortCount")
    )
    weight_metric = (
        metrics.get("max_weight") or metrics.get("maxWeight") or metrics.get("weight")
    )
    con_details: list[str] = []
    if long_cnt is not None and short_cnt is not None:
        active_cnt = int(long_cnt) + int(short_cnt)
        con_details.append(
            f"Active stock holdings: {active_cnt} instruments (long: {int(long_cnt)}, short: {int(short_cnt)})"
        )
    if weight_metric is not None:
        try:
            con_details.append(f"Max single asset weight: {float(weight_metric):.2%}")
        except ValueError, TypeError:
            pass

    detail_str = f" ({', '.join(con_details)})." if con_details else "."
    con_msg = (
        f"Candidate evaluation identified portfolio weight concentration (CONCENTRATED_WEIGHT){detail_str} "
        "Extreme capital allocation on a narrow subset of assets breaches universe risk thresholds."
    )
    if pnl_val != 0.0:
        con_msg += f" Observed PnL: ${pnl_val:,.0f}."
    return con_msg


def build_evaluation_reflection_feedback(
    candidate_expr: str,
    metrics: dict[str, float] | None = None,
    rejection_reasons: list[str] | None = None,
    policy: Any = None,
) -> str:
    """Construct actionable, objective reflection guidance for candidate evaluation failures.

    Return objective metrics and trade-offs without copying the candidate
    expression or prescribing specific operators to the LLM.
    """
    metrics = metrics or {}
    rejection_reasons = rejection_reasons or []
    reasons_upper = [r.upper() for r in rejection_reasons]

    min_sharpe, min_fitness, max_turnover, max_concentration = _feedback_thresholds(
        policy, metrics
    )

    sharpe_val = metrics.get("sharpe", 0.0)
    fitness_val = metrics.get("fitness", 0.0)
    pnl_val = metrics.get("pnl", 0.0)
    turnover_val = metrics.get("turnover", 0.0)

    has_turnover = any("TURNOVER" in r for r in reasons_upper) or (
        max_turnover is not None and turnover_val > max_turnover
    )
    has_concentrated = any(
        term in r
        for r in reasons_upper
        for term in ("CONCENTRATED_WEIGHT", "WEIGHT_CONCENTRATION")
    ) or (
        max_concentration is not None
        and metrics.get("concentration", 0.0) > max_concentration
    )
    has_low_sharpe = any("SHARPE" in r for r in reasons_upper) or (
        min_sharpe is not None and sharpe_val < min_sharpe
    )
    has_low_fitness = any("FITNESS" in r for r in reasons_upper) or (
        min_fitness is not None and fitness_val < min_fitness
    )

    parts: list[str] = []

    if any("SUB_UNIVERSE" in reason for reason in reasons_upper):
        parts.append(
            "Sub-universe Sharpe failed its configured threshold. This does not establish "
            "weight concentration or a sparsity cause."
        )

    if has_concentrated:
        parts.append(_concentration_message(metrics, pnl_val))

    if (
        (has_low_sharpe or has_low_fitness)
        and not has_turnover
        and not has_concentrated
    ):
        sharpe_str = f"Sharpe={sharpe_val:.2f}"
        if min_sharpe is not None:
            gap = min_sharpe - sharpe_val
            sharpe_str += f" (policy hurdle: {min_sharpe:.2f}, deficit: {gap:.2f})"

        fitness_str = f"Fitness={fitness_val:.2f}"
        if min_fitness is not None:
            gap_fit = min_fitness - fitness_val
            fitness_str += (
                f" (policy hurdle: {min_fitness:.2f}, deficit: {gap_fit:.2f})"
            )

        reasons_str = f" ({', '.join(rejection_reasons)})" if rejection_reasons else ""
        parts.append(
            f"Candidate evaluation failed with sub-threshold {sharpe_str} or {fitness_str}{reasons_str}."
        )

    if has_turnover:
        to_str = f"turnover={turnover_val:.4f}"
        if max_turnover is not None:
            excess = turnover_val - max_turnover
            to_str += f" (policy max: {max_turnover:.4f}, excess: +{excess:.4f})"

        parts.append(f"Candidate evaluation failed with HIGH_TURNOVER ({to_str}).")

    if any("SELF_CORRELATION" in r or "CORRELATION" in r for r in reasons_upper):
        parts.append("Candidate evaluation failed with SELF_CORRELATION.")

    if not parts:
        parts.append(
            f"Candidate evaluation failed with reason codes: {', '.join(rejection_reasons)}."
        )

    return " ".join(parts)


def _metric_quality_issue(simulation: SimulationResult) -> str | None:
    """Flag successful results whose payload is not metric-complete."""
    numeric_metrics = [
        value
        for value in simulation.metrics.values()
        if isinstance(value, (int, float))
    ]
    if (
        simulation.status == ExternalOperationStatus.SUCCEEDED
        and simulation.metrics.get("fitness") is None
        and numeric_metrics
        and all(value == 0 for value in numeric_metrics)
    ):
        return "METRICS_EXTRACTION_SUSPECT:fitness_missing_all_numeric_metrics_zero"
    return None


def _build_evaluation_failure_context(
    current: GraphStateModel,
    rejection_reasons: list[str],
    metrics: dict[str, Any] | None,
    checks: list[dict[str, Any]] | None,
) -> Any:
    failure_code = rejection_reasons[0] if rejection_reasons else "EVALUATION_FAILED"
    sim_metrics = dict(metrics or {})
    pol_thresholds: dict[str, float] = {}
    if current.evaluation_policy:
        ep = current.evaluation_policy
        for field in ("min_sharpe", "max_turnover", "min_fitness", "min_margin"):
            val = getattr(ep, field, None)
            if val is not None:
                key = field.replace("min_", "").replace("max_", "")
                try:
                    pol_thresholds[key] = float(val)
                except ValueError, TypeError:
                    pass
    quality_flags = tuple(
        str(chk.get("name", ""))
        for chk in (checks or [])
        if isinstance(chk, dict) and chk.get("result") == "FAIL"
    )
    return make_failure_context(
        current,
        failure_code,
        observed_metrics={
            k: float(v)
            for k, v in sim_metrics.items()
            if isinstance(v, (int, float)) and v is not None
        },
        active_policy_thresholds=pol_thresholds,
        quality_flags=quality_flags,
    )


def sibling_support_for(current: GraphStateModel, candidate_id: str) -> int | None:
    """Same-hypothesis siblings backing ``candidate_id`` at the policy's Sharpe floor."""
    hypothesis = current.current_hypothesis
    if hypothesis is None:
        return None
    return sibling_support(
        current.experiments,
        hypothesis.hypothesis_id,
        candidate_id,
        current.evaluation_policy.min_sharpe,
    )
