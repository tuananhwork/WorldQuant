"""Report for alphas that clear the in-sample thresholds, led by their self-correlation."""

from __future__ import annotations

import logging
from collections.abc import Iterable
from typing import Any

from brain_research.domain.models import CandidateExperiment
from brain_research.domain.models_execution import EvaluationDecision

logger = logging.getLogger(__name__)

__all__ = [
    "is_pass_payload",
    "refresh_missing_self_correlation",
    "self_correlation_limit",
    "sibling_support",
]

# How far below the Sharpe floor a sibling may sit and still count as agreeing evidence.
_SIBLING_SHARPE_MARGIN = 0.15

_SELF_CORRELATION_REASON = "WQ_CHECK_FAILED:SELF_CORRELATION"


def _only_self_correlation_failed(decision: EvaluationDecision) -> bool:
    reasons = decision.rejection_reasons
    return bool(reasons) and all(
        reason.startswith(_SELF_CORRELATION_REASON) for reason in reasons
    )


def is_pass_payload(
    decision: EvaluationDecision,
    alpha_id: str | None,
    limit: float | None,
    siblings: int | None = None,
) -> dict[str, Any]:
    """Event payload for an alpha that cleared in-sample; empty for any other outcome.

    A platform self-correlation that is missing is reported as ``UNAVAILABLE`` rather
    than left out, so a clean-looking alpha is never mistaken for a verified one.
    """
    if not (decision.passed or _only_self_correlation_failed(decision)):
        return {}
    value = decision.scorecard.get("self_correlation")
    if value is None:
        status = "UNAVAILABLE"
    elif _only_self_correlation_failed(decision):
        status = "FAIL"
    else:
        status = "PASS"
    payload: dict[str, Any] = {
        "passed": decision.passed,
        "alpha_id": alpha_id,
        "sharpe": decision.scorecard.get("sharpe"),
        "fitness": decision.scorecard.get("fitness"),
        "turnover": decision.scorecard.get("turnover"),
        "self_correlation_limit": limit,
        "self_correlation_status": status,
    }
    if value is not None:
        payload["self_correlation"] = round(float(value), 4)
        payload["self_correlation_source"] = decision.scorecard.get(
            "self_correlation_source", "PLATFORM"
        )
    if siblings is not None:
        payload["sibling_support"] = siblings
    return payload


def sibling_support(
    experiments: Iterable[CandidateExperiment],
    hypothesis_id: str,
    candidate_id: str,
    min_sharpe: float | None,
) -> int | None:
    """Count same-hypothesis siblings whose Sharpe is near or above the policy floor.

    An in-sample pass with no agreeing sibling is more likely selection noise than signal;
    None means the policy sets no Sharpe floor, so nothing can be said.
    """
    if min_sharpe is None:
        return None
    floor = min_sharpe - _SIBLING_SHARPE_MARGIN
    return sum(
        1
        for experiment in experiments
        if experiment.hypothesis_id == hypothesis_id
        and experiment.candidate.candidate_id != candidate_id
        and float(experiment.metrics.get("sharpe", float("-inf"))) >= floor
    )


def self_correlation_limit(policy: Any) -> float | None:
    """The policy's maximum self-correlation, or None when it sets none."""
    value = getattr(policy, "max_self_correlation", None)
    return float(value) if isinstance(value, (int, float)) else None


def refresh_missing_self_correlation(browser: Any, items: list[dict[str, Any]]) -> None:
    """Read the platform's current self-correlation for listed alphas that lack one.

    Only alphas without a stored value are queried; a platform failure or an empty reply
    leaves the entry unavailable instead of guessing.
    """
    fetch = getattr(browser, "fetch_alpha_check", None)
    if not callable(fetch):
        return
    for item in items:
        alpha_id = item.get("alpha_id")
        if item.get("self_correlation") is not None or not alpha_id:
            continue
        try:
            check = (fetch(alpha_id) or {}).get("SELF_CORRELATION") or {}
        except Exception as exc:
            logger.warning("Self-correlation lookup failed for %s: %s", alpha_id, exc)
            continue
        value = check.get("value")
        if isinstance(value, (int, float)):
            item["self_correlation"] = round(float(value), 4)
            item["self_correlation_status"] = "LIVE"
            item["self_correlation_verdict"] = check.get("result")
