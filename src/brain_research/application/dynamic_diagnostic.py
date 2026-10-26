"""Dynamic diagnostic reflection engine for WorldQuant BRAIN simulation failures.

Provides unbiased quantitative failure diagnosis, operator family recommendations,
and zero-template prompt context compilation across the 5 core WQB simulation error categories.
"""

from __future__ import annotations

from typing import Any

from brain_research.domain.models import (
    DiagnosticCategory,
    DiagnosticCue,
    DiagnosticFeedback,
    DiagnosticSeverity,
)
from brain_research.domain.policy_thresholds import resolve_policy_thresholds


def _safe_float(val: Any) -> float | None:
    """Safely convert value to float, returning None on failure."""
    if val is None:
        return None
    try:
        return float(val)
    except ValueError, TypeError:
        return None


def _extract_metric(scorecard: dict[str, Any], *candidate_keys: str) -> float | None:
    """Extract first matching metric from scorecard case-insensitively."""
    lower_map = {k.lower().replace("_", ""): v for k, v in scorecard.items()}
    for key in candidate_keys:
        norm = key.lower().replace("_", "")
        if norm in lower_map:
            val = _safe_float(lower_map[norm])
            if val is not None:
                return val
    return None


def _is_check_failed(check: dict[str, Any], target_name: str) -> bool:
    """Check if a check dict corresponds to target_name and failed."""
    name = str(check.get("name", "")).upper()
    target = target_name.upper()
    if name != target and target not in name:
        return False
    result = check.get("result")
    if isinstance(result, str) and result.upper() in ("FAIL", "FAILED", "ERROR"):
        return True
    if result is False:
        return True
    if check.get("passed") is False:
        return True
    return False


def build_simulation_diagnostics(
    checks: list[dict[str, Any]],
    scorecard: dict[str, float],
    expression: str | None = None,
    policy: Any | None = None,
) -> list[DiagnosticFeedback]:
    """Analyze simulation checks and scorecard to identify quantitative failure modes.

    Covers 5 core WQB simulation error categories:
      1. CONCENTRATED_WEIGHT
      2. LOW_SUB_UNIVERSE_SHARPE
      3. HIGH_TURNOVER / LOW_TURNOVER
      4. LOW_SHARPE
      5. LOW_FITNESS

    Returns prioritized DiagnosticFeedback objects holding observed values versus policy
    thresholds. They never prescribe operators, families, or structures.
    """
    from brain_research.config import load_settings

    settings = load_settings()

    thresholds = resolve_policy_thresholds(policy, settings)
    max_to = thresholds.max_turnover
    min_to = thresholds.min_turnover
    min_sh = thresholds.min_sharpe
    min_fit = thresholds.min_fitness

    raw_max_conc = getattr(policy, "max_concentration", None)
    max_conc = (
        float(raw_max_conc)
        if raw_max_conc is not None
        else float(settings.evaluation_max_concentration)
    )

    raw_sub_sh = getattr(policy, "min_sub_universe_sharpe", None) or getattr(
        policy, "sub_universe_sharpe", None
    )
    sub_sh_thresh = (
        float(raw_sub_sh)
        if raw_sub_sh is not None
        else float(settings.evaluation_screening_sub_universe_sharpe or 0.37)
    )

    raw_min_pos = getattr(policy, "min_stock_count", None) or getattr(
        policy, "min_positions", None
    )
    min_positions = (
        float(raw_min_pos)
        if raw_min_pos is not None
        else float(settings.evaluation_min_stock_count)
    )

    diagnostics: list[DiagnosticFeedback] = []

    # -------------------------------------------------------------------------
    # 1. CONCENTRATED_WEIGHT
    # -------------------------------------------------------------------------
    cw_check_failed = any(_is_check_failed(c, "CONCENTRATED_WEIGHT") for c in checks)
    weight_val = _extract_metric(
        scorecard, "weight", "max_weight", "maxWeight", "concentrated_weight"
    )
    long_count = _extract_metric(scorecard, "longCount", "long_count")
    short_count = _extract_metric(scorecard, "shortCount", "short_count")

    is_cw = (
        cw_check_failed
        or (weight_val is not None and weight_val > max_conc)
        or (long_count is not None and long_count < min_positions)
        or (short_count is not None and short_count < min_positions)
    )

    if is_cw:
        cues: list[DiagnosticCue] = []
        if weight_val is not None and weight_val > max_conc:
            cues.append(
                DiagnosticCue(
                    metric_name="max_weight",
                    observed_value=weight_val,
                    threshold_value=max_conc,
                    message=f"Portfolio weight exceeded maximum allowable single-stock concentration limit ({max_conc:.2f}).",
                )
            )
        if long_count is not None and long_count < min_positions:
            cues.append(
                DiagnosticCue(
                    metric_name="long_count",
                    observed_value=long_count,
                    threshold_value=min_positions,
                    message=f"Long position count fell below minimum universe diversification threshold ({int(min_positions)} stocks).",
                )
            )
        if short_count is not None and short_count < min_positions:
            cues.append(
                DiagnosticCue(
                    metric_name="short_count",
                    observed_value=short_count,
                    threshold_value=min_positions,
                    message=f"Short position count fell below minimum universe diversification threshold ({int(min_positions)} stocks).",
                )
            )
        if not cues and cw_check_failed:
            cues.append(
                DiagnosticCue(
                    metric_name="concentrated_weight_check",
                    observed_value=None,
                    threshold_value=max_conc,
                    message="WorldQuant simulation check 'CONCENTRATED_WEIGHT' failed.",
                )
            )

        evidence: dict[str, Any] = {}
        if weight_val is not None:
            evidence["max_weight"] = weight_val
        if long_count is not None:
            evidence["longCount"] = long_count
        if short_count is not None:
            evidence["shortCount"] = short_count
        if expression:
            evidence["expression"] = expression

        diagnostics.append(
            DiagnosticFeedback(
                category=DiagnosticCategory.CONCENTRATED_WEIGHT,
                severity=DiagnosticSeverity.FATAL,
                title="Concentrated Weight / Low Diversification",
                summary="Portfolio weight concentration limits violated or stock counts fell below diversification threshold.",
                cues=cues,
                quantitative_evidence=evidence,
            )
        )

    # -------------------------------------------------------------------------
    # 2. LOW_SUB_UNIVERSE_SHARPE
    # -------------------------------------------------------------------------
    sub_sharpe_check_failed = any(
        _is_check_failed(c, "SUB_UNIVERSE_SHARPE")
        or _is_check_failed(c, "LOW_SUB_UNIVERSE_SHARPE")
        for c in checks
    )
    sub_sharpe = _extract_metric(
        scorecard, "sub_universe_sharpe", "subUniverseSharpe", "sub_sharpe"
    )

    is_low_sub_sharpe = sub_sharpe_check_failed or (
        sub_sharpe is not None and sub_sharpe < sub_sh_thresh
    )

    if is_low_sub_sharpe:
        cues = []
        if sub_sharpe is not None:
            cues.append(
                DiagnosticCue(
                    metric_name="sub_universe_sharpe",
                    observed_value=sub_sharpe,
                    threshold_value=sub_sh_thresh,
                    message=f"Sub-universe Sharpe ratio is below the minimum viability threshold of {sub_sh_thresh:.2f}.",
                )
            )
        else:
            cues.append(
                DiagnosticCue(
                    metric_name="sub_universe_sharpe_check",
                    observed_value=None,
                    threshold_value=sub_sh_thresh,
                    message="WorldQuant simulation check 'SUB_UNIVERSE_SHARPE' failed.",
                )
            )

        evidence = {}
        if sub_sharpe is not None:
            evidence["sub_universe_sharpe"] = sub_sharpe

        diagnostics.append(
            DiagnosticFeedback(
                category=DiagnosticCategory.LOW_SUB_UNIVERSE_SHARPE,
                severity=DiagnosticSeverity.CRITICAL,
                title="Low Sub-Universe Sharpe Ratio",
                summary="Alpha performance degrades severely on liquid large-cap sub-universes.",
                cues=cues,
                quantitative_evidence=evidence,
            )
        )

    # -------------------------------------------------------------------------
    # 3. TURNOVER (HIGH_TURNOVER / LOW_TURNOVER)
    # -------------------------------------------------------------------------
    turnover = _extract_metric(scorecard, "turnover")
    turnover_check_failed = any(_is_check_failed(c, "TURNOVER") for c in checks)
    high_turnover_check = any(_is_check_failed(c, "HIGH_TURNOVER") for c in checks)
    low_turnover_check = any(_is_check_failed(c, "LOW_TURNOVER") for c in checks)

    is_high_turnover = high_turnover_check or (
        turnover is not None and turnover > max_to
    )
    is_low_turnover = low_turnover_check or (turnover is not None and turnover < min_to)

    if turnover_check_failed and not (is_high_turnover or is_low_turnover):
        if turnover is not None:
            if turnover > max_to:
                is_high_turnover = True
            elif turnover < min_to:
                is_low_turnover = True
            else:
                is_high_turnover = True  # default to high turnover when ambiguous
        else:
            is_high_turnover = True

    if is_high_turnover:
        cues = [
            DiagnosticCue(
                metric_name="turnover",
                observed_value=turnover,
                threshold_value=max_to,
                message=f"Daily portfolio turnover exceeds the upper limit of {max_to:.2f}.",
            )
        ]
        evidence = {"turnover": turnover} if turnover is not None else {}
        diagnostics.append(
            DiagnosticFeedback(
                category=DiagnosticCategory.HIGH_TURNOVER,
                severity=DiagnosticSeverity.CRITICAL,
                title="Excessive Portfolio Turnover",
                summary=f"Turnover exceeds maximum allowable threshold ({max_to:.2f}), indicating excessive portfolio churn.",
                cues=cues,
                quantitative_evidence=evidence,
            )
        )
    elif is_low_turnover:
        cues = [
            DiagnosticCue(
                metric_name="turnover",
                observed_value=turnover,
                threshold_value=min_to,
                message=f"Daily portfolio turnover is below the minimum threshold of {min_to:.2f}.",
            )
        ]
        evidence = {"turnover": turnover} if turnover is not None else {}
        diagnostics.append(
            DiagnosticFeedback(
                category=DiagnosticCategory.LOW_TURNOVER,
                severity=DiagnosticSeverity.CRITICAL,
                title="Insufficient Portfolio Turnover",
                summary=f"Turnover falls below minimum threshold ({min_to:.2f}), indicating frozen or excessively static allocations.",
                cues=cues,
                quantitative_evidence=evidence,
            )
        )

    # -------------------------------------------------------------------------
    # 4. LOW_SHARPE
    # -------------------------------------------------------------------------
    sharpe = _extract_metric(scorecard, "sharpe", "is_sharpe")
    if sharpe is not None and sharpe < min_sh:
        cues = [
            DiagnosticCue(
                metric_name="sharpe",
                observed_value=sharpe,
                threshold_value=min_sh,
                message=f"Annualized in-sample Sharpe ratio is below the required hurdle rate of {min_sh:.2f}.",
            )
        ]
        diagnostics.append(
            DiagnosticFeedback(
                category=DiagnosticCategory.LOW_SHARPE,
                severity=DiagnosticSeverity.CRITICAL,
                title="Low In-Sample Sharpe Ratio",
                summary=f"In-sample Sharpe ratio fails to achieve the minimum hurdle rate ({min_sh:.2f}).",
                cues=cues,
                quantitative_evidence={"sharpe": sharpe},
            )
        )

    # -------------------------------------------------------------------------
    # 5. LOW_FITNESS & NEAR_MISS_FITNESS_TURNOVER_CHURN
    # -------------------------------------------------------------------------
    fitness_check = next(
        (
            c
            for c in checks
            if _is_check_failed(c, "LOW_FITNESS") or _is_check_failed(c, "FITNESS")
        ),
        None,
    )
    effective_min_fit = min_fit
    if fitness_check is not None:
        check_limit = _safe_float(
            fitness_check.get("limit") or fitness_check.get("threshold")
        )
        if check_limit is not None and check_limit > effective_min_fit:
            effective_min_fit = check_limit

    has_fitness_rejection = fitness_check is not None
    fitness = _extract_metric(scorecard, "fitness")
    if fitness is not None and (fitness < effective_min_fit or has_fitness_rejection):
        margin = _extract_metric(scorecard, "margin")
        effective_margin = margin if margin is not None else 0.0
        is_near_miss = bool(
            sharpe is not None
            and sharpe >= min_sh
            and settings.near_miss_fitness_min
            <= fitness
            <= settings.near_miss_fitness_max
            and turnover is not None
            and (
                turnover > settings.churn_turnover_extreme
                or (
                    turnover > settings.churn_turnover_tier3_threshold
                    and (
                        sharpe < settings.churn_tier3_min_sharpe
                        or effective_margin < settings.margin_tier3_min
                    )
                )
                or (
                    settings.churn_turnover_tier2_threshold
                    < turnover
                    <= settings.churn_turnover_tier3_threshold
                    and effective_margin < settings.margin_tier2_min
                )
                or (
                    settings.churn_turnover_tier1_threshold
                    < turnover
                    <= settings.churn_turnover_tier2_threshold
                    and effective_margin < settings.margin_tier_floor
                )
            )
        )

        if is_near_miss:
            turnover_thresh = (
                0.30 if (margin is not None and margin >= 0.0006) else 0.10
            )
            margin_str = f"{margin * 10000:.1f} bps" if margin is not None else "N/A"
            cues = [
                DiagnosticCue(
                    metric_name="fitness",
                    observed_value=fitness,
                    threshold_value=effective_min_fit,
                    message=f"Fitness is in near-miss range ({fitness:.2f} in [0.70, 0.99]) due to elevated turnover churn ({turnover:.2%}) relative to trade margin ({margin_str}).",
                ),
                DiagnosticCue(
                    metric_name="turnover",
                    observed_value=turnover,
                    threshold_value=turnover_thresh,
                    message=f"Daily turnover ({turnover:.2%}) with margin {margin_str} erodes Fitness below the {effective_min_fit:.2f} hurdle.",
                ),
                DiagnosticCue(
                    metric_name="sharpe",
                    observed_value=sharpe,
                    threshold_value=min_sh,
                    message=f"In-sample Sharpe ({sharpe:.2f}) meets hurdle rate ({min_sh:.2f}), confirming strong underlying predictive signal.",
                ),
            ]
            evidence = {
                "fitness": fitness,
                "sharpe": sharpe,
                "turnover": turnover,
                "fault_culprit": "NEAR_MISS_FITNESS_TURNOVER_CHURN",
                "actionable_prescription": "Observed turnover is eroding fitness relative to trade margin. Enhance signal conviction or calibrate temporal persistence to elevate the return-to-turnover ratio above policy threshold.",
            }
            diagnostics.append(
                DiagnosticFeedback(
                    category=DiagnosticCategory.NEAR_MISS_FITNESS_TURNOVER_CHURN,
                    severity=DiagnosticSeverity.CRITICAL,
                    title="Near-Miss Fitness Bottleneck (Turnover Churn)",
                    summary=f"Near-miss fitness bottleneck: High Sharpe ({sharpe:.2f} >= {min_sh:.2f}) but misses Fitness ({fitness:.2f} < {effective_min_fit:.2f}) due to elevated turnover ({turnover:.2%}). Calibrate temporal persistence to suppress churn and elevate return-to-turnover ratio.",
                    cues=cues,
                    quantitative_evidence=evidence,
                )
            )
        else:
            cues = [
                DiagnosticCue(
                    metric_name="fitness",
                    observed_value=fitness,
                    threshold_value=effective_min_fit,
                    message=f"Fitness is below {effective_min_fit:.2f}, indicating poor return per unit of portfolio turnover.",
                )
            ]
            diagnostics.append(
                DiagnosticFeedback(
                    category=DiagnosticCategory.LOW_FITNESS,
                    severity=DiagnosticSeverity.CRITICAL,
                    title="Low Simulation Fitness",
                    summary=f"Fitness score is below {effective_min_fit:.2f} due to high turnover relative to annualized returns.",
                    cues=cues,
                    quantitative_evidence={"fitness": fitness},
                )
            )

    return diagnostics


def format_diagnostic_cues_for_prompt(diagnostics: list[DiagnosticFeedback]) -> str:
    """Format diagnostic feedback items into an academic, unbiased English prompt context.

    Mandates:
      - Zero-Template Mandate: Never emit hardcoded AST wrapper templates.
      - Quantitative Evidence: Explicitly display observed values vs policy thresholds.
      - Operator Families & Trade-offs: Provide multiple operator choices with mathematical rationale
        and trade-offs to allow autonomous LLM reasoning.
    """
    if not diagnostics:
        return ""

    lines: list[str] = [
        "[QUANTITATIVE DIAGNOSTIC REFLECTION - Observed Simulation Failures]",
        "The following quantitative failure modes were detected during simulation.",
        "These are observed metrics against active policy thresholds; they do not prescribe any structure.",
        "",
    ]

    for diag in diagnostics:
        lines.append(
            f"- Category: {diag.category.value} (Severity: {diag.severity.value})"
        )
        lines.append(f"  Summary: {diag.summary}")

        if diag.quantitative_evidence:
            ev_str = ", ".join(
                f"{k}={v}"
                for k, v in diag.quantitative_evidence.items()
                if k != "expression"
            )
            if ev_str:
                lines.append(f"  Observed Evidence: {ev_str}")

        if diag.cues:
            lines.append("  Quantitative Cues:")
            for cue in diag.cues:
                obs_str = (
                    f"{cue.observed_value:.4f}"
                    if cue.observed_value is not None
                    else "N/A"
                )
                thresh_str = (
                    f"{cue.threshold_value:.4f}"
                    if cue.threshold_value is not None
                    else "N/A"
                )
                delta_str = ""
                if cue.observed_value is not None and cue.threshold_value is not None:
                    delta = cue.observed_value - cue.threshold_value
                    delta_str = f" (Delta: {delta:+.4f})"
                lines.append(
                    f"    * {cue.metric_name.upper()}: Observed {obs_str} vs Threshold {thresh_str}{delta_str} -> {cue.message}"
                )

        lines.append("")

    return "\n".join(lines).rstrip()
