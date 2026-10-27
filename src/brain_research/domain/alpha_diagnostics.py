"""Alpha diagnostics: normalize_failure_check_key, _check_metric_lookup, _scorecard_value, _format_number and related definitions."""

from __future__ import annotations

import logging
from typing import Any

from brain_research.domain.expression_limits import (
    FITNESS_TURNOVER_FLOOR,
)
from brain_research.llm_contracts.refinement import (
    SyntaxRepairResponse as SyntaxRepairResponse,
)

logger = logging.getLogger(__name__)


def normalize_failure_check_key(raw_name: str) -> str:
    name = str(raw_name).strip().upper()
    for prefix in ("THRESHOLD_FAILED:", "WQ_CHECK_FAILED:", "CHECK_FAILED:"):
        if name.startswith(prefix):
            name = name[len(prefix) :]
    if name.startswith("LOW_"):
        name = name[4:]
    elif name.startswith("HIGH_"):
        name = name[5:]
    return name


def _check_metric_lookup() -> dict[str, tuple[str, Any]]:
    """Scorecard field and policy limit per failed-check key (limits come from Settings)."""
    from brain_research.config import load_settings
    from brain_research.domain.policy_thresholds import resolve_policy_thresholds

    thresholds = resolve_policy_thresholds()
    settings = load_settings()
    return {
        "SHARPE": ("is_sharpe", thresholds.min_sharpe),
        "FITNESS": ("is_fitness", thresholds.min_fitness),
        "TURNOVER": ("is_turnover", thresholds.max_turnover),
        "DRAWDOWN": ("is_drawdown", settings.evaluation_max_drawdown),
        "MARGIN": ("is_margin", settings.evaluation_min_margin),
        "CONCENTRATED_WEIGHT": ("max_weight", settings.evaluation_max_concentration),
        "SUB_UNIVERSE_SHARPE": (
            "sub_universe_sharpe",
            settings.evaluation_min_sub_universe_sharpe,
        ),
        "UNITS": ("units_warning", "NO_WARNINGS"),
    }


def _scorecard_value(scorecard: dict[str, Any], *keys: str) -> Any:
    """First non-None scorecard entry among ``keys``."""
    for key in keys:
        if scorecard.get(key) is not None:
            return scorecard[key]
    return None


def _format_number(value: Any, spec: str) -> str:
    return format(value, spec) if isinstance(value, (int, float)) else str(value)


def _fitness_diagnostic(
    scorecard: dict[str, Any], observed: Any, limit: Any, min_sharpe: float
) -> str:
    """Observed Fitness against its formula inputs, without prescribing a remedy."""
    obs_sh = _scorecard_value(scorecard, "is_sharpe", "sharpe")
    obs_ret = _scorecard_value(scorecard, "is_returns", "returns")
    obs_to = _scorecard_value(scorecard, "is_turnover", "turnover")
    to_info = (
        f" (observed Turnover: {obs_to:.1%})"
        if isinstance(obs_to, (int, float))
        else ""
    )
    parts = [
        f"Fitness: observed {_format_number(observed, '.2f')} failed required threshold {_format_number(limit, '.2f')}.",
        f"WorldQuant Brain computes Fitness = Sharpe * sqrt(|Annualized_Returns| / max(Turnover, {FITNESS_TURNOVER_FLOOR:g})).",
    ]
    at_floor = isinstance(obs_to, (int, float)) and obs_to <= FITNESS_TURNOVER_FLOOR
    if isinstance(obs_sh, (int, float)) and obs_sh <= 0.0:
        parts.append(
            f"Observed Sharpe ({obs_sh:.2f}) is non-positive{to_info}; Fitness cannot be positive when Sharpe is negative or zero."
        )
        if at_floor:
            parts.append(
                f"Observed Turnover is already below the {FITNESS_TURNOVER_FLOOR:.1%} denominator floor."
            )
    elif at_floor:
        parts.append(
            f"Observed Turnover{to_info} is at or below the {FITNESS_TURNOVER_FLOOR:.1%} denominator floor, so the Fitness denominator no longer changes with Turnover."
        )
    else:
        parts.append(
            f"Position churn{to_info} enters the Fitness denominator as Turnover."
        )
        if (
            isinstance(obs_sh, (int, float))
            and obs_sh >= min_sharpe
            and isinstance(obs_ret, (int, float))
            and obs_ret > 0.0
            and isinstance(obs_to, (int, float))
            and obs_to > 0.0
        ):
            req_fit = (
                float(limit) if isinstance(limit, (int, float)) and limit > 0 else 1.0
            )
            max_allowed_to = obs_ret * ((obs_sh / req_fit) ** 2)
            excess = max(0.0, obs_to - max_allowed_to)
            parts.append(
                f"Turnover ceiling implied by Fitness >= {req_fit:.2f} at the observed Sharpe and returns: "
                f"{max_allowed_to:.1%} (current: {obs_to:.1%}, excess over ceiling: {excess:.1%})."
            )
    return " ".join(parts)


def _check_diagnostic(
    norm_key: str,
    observed: Any,
    limit: Any,
    scorecard: dict[str, Any],
    min_sharpe: float,
    provided: Any = None,
) -> str:
    """Observation-only diagnostic for one failed check (no operators or remedies)."""
    if norm_key == "CONCENTRATED_WEIGHT":
        return (
            f"Weight Concentration: observed max weight ({_format_number(observed, '.4f')}) failed "
            f"required threshold ({_format_number(limit, '.2f')}). The check does not establish a cause."
        )
    if norm_key == "SUB_UNIVERSE_SHARPE":
        return (
            f"Sub-Universe Robustness: observed Sub-Universe Sharpe ({_format_number(observed, '.2f')}) failed "
            f"required threshold ({_format_number(limit, '.2f')}). This is not a concentration failure and "
            "does not establish a coverage or sparsity cause."
        )
    if norm_key == "UNITS":
        return (
            "Units Warning: the expression combines dimensionally mismatched fields or adds "
            "unscaled constants to dimensional variables."
        )
    if norm_key == "FITNESS":
        return _fitness_diagnostic(scorecard, observed, limit, min_sharpe)
    if provided and "failed validation" not in str(provided).lower():
        return str(provided)
    if observed is not None:
        return f"Metric {norm_key} breached policy bounds (observed: {observed}, required: {limit})."
    return f"Metric {norm_key} failed evaluation policy bounds."


def _extract_failed_checks_and_cues(
    scorecard: dict[str, Any] | None = None,
    rejection_reasons: list[str] | None = None,
    failed_checks_raw: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Deduplicate check failures and map to observed metrics without tautological text."""
    scorecard = scorecard or {}
    metric_lookup = _check_metric_lookup()
    min_sharpe = metric_lookup["SHARPE"][1]
    formatted_cues: list[dict[str, Any]] = []
    seen_normalized_keys: set[str] = set()

    for chk in failed_checks_raw or []:
        if not isinstance(chk, dict):
            continue
        raw_name = str(chk.get("name", "")).upper()
        norm_key = normalize_failure_check_key(raw_name)
        if not norm_key or norm_key in seen_normalized_keys:
            continue
        seen_normalized_keys.add(norm_key)
        val = chk.get("value")
        limit = (
            chk.get("limit") or chk.get("threshold") or chk.get("required_threshold")
        )
        if val is None and norm_key in metric_lookup:
            field_name, default_limit = metric_lookup[norm_key]
            val = _scorecard_value(scorecard, field_name, norm_key.lower())
            if limit is None:
                limit = default_limit
        diag = _check_diagnostic(
            norm_key,
            val,
            limit,
            scorecard,
            min_sharpe,
            provided=chk.get("diagnostic") or chk.get("message"),
        )
        formatted_cues.append(
            {
                "check_name": raw_name,
                "observed_value": val if val is not None else "N/A",
                "required_threshold": limit if limit is not None else "N/A",
                "severity": "CRITICAL",
                "economic_diagnostic": diag,
            }
        )

    for reason in rejection_reasons or []:
        raw_name = str(reason).strip()
        norm_key = normalize_failure_check_key(raw_name)
        if not norm_key or norm_key in seen_normalized_keys:
            continue
        seen_normalized_keys.add(norm_key)
        val = None
        limit = "N/A"
        if norm_key in metric_lookup:
            field_name, limit = metric_lookup[norm_key]
            val = _scorecard_value(scorecard, field_name, norm_key.lower())
        formatted_cues.append(
            {
                "check_name": raw_name,
                "observed_value": val if val is not None else "NON_COMPLIANT",
                "required_threshold": limit,
                "severity": "CRITICAL",
                "economic_diagnostic": _check_diagnostic(
                    norm_key, val, limit, scorecard, min_sharpe
                ),
            }
        )

    return formatted_cues
