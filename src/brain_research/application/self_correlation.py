"""Self-correlation of a passing alpha: platform verdict when ready, local estimate otherwise."""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Literal

from brain_research.config import Settings
from brain_research.domain.models_execution import EvaluationDecision

logger = logging.getLogger(__name__)

__all__ = [
    "SelfCorrelationReading",
    "apply_self_correlation",
    "gate_self_correlation",
    "read_self_correlation",
]

Source = Literal["PLATFORM", "LOCAL", "UNAVAILABLE"]
_FAIL_REASON = "WQ_CHECK_FAILED:SELF_CORRELATION"


@dataclass(frozen=True)
class SelfCorrelationReading:
    """One self-correlation figure, whether it passes the limit, and where it came from."""

    value: float | None
    passed: bool | None
    source: Source
    correlated_alpha_id: str | None = None


LOCAL_PNL_RETRIES = 3
LOCAL_PNL_RETRY_SECONDS = 20.0


def read_self_correlation(
    browser: Any,
    alpha_id: str,
    limit: float,
    *,
    sleep: Callable[[float], None] = time.sleep,
) -> SelfCorrelationReading:
    """Read the platform's SELF_CORRELATION check, falling back to the local estimate.

    The platform check is computed asynchronously and is often still pending right after a
    simulation; the local estimate (daily-PnL correlation with stored submitted alphas over
    the same window) matches it closely and stands in until the platform value exists.
    """
    platform = _platform_reading(browser, alpha_id)
    if platform is not None:
        return platform
    local = getattr(browser, "local_self_correlation", None)
    if callable(local):
        # The platform publishes daily PnL shortly after a simulation completes; wait
        # briefly rather than report UNAVAILABLE (E563W0QP: ready within minutes).
        result = None
        retries = LOCAL_PNL_RETRIES if _platform_pending(browser, alpha_id) else 0
        for attempt in range(retries + 1):
            if attempt:
                sleep(LOCAL_PNL_RETRY_SECONDS)
            try:
                result = local(alpha_id)
            except Exception as exc:
                logger.warning(
                    "Local self-correlation failed for %s: %s", alpha_id, exc
                )
                result = None
            if result is not None:
                break
        if (
            isinstance(result, tuple)
            and len(result) == 2
            and isinstance(result[0], (int, float))
            and not isinstance(result[0], bool)
        ):
            value, correlated_id = result
            return SelfCorrelationReading(
                value=round(float(value), 4),
                passed=float(value) <= limit,
                source="LOCAL",
                correlated_alpha_id=str(correlated_id) if correlated_id else None,
            )
    return SelfCorrelationReading(value=None, passed=None, source="UNAVAILABLE")


def _platform_pending(browser: Any, alpha_id: str) -> bool:
    """True while the platform has no finished check yet (none reported, or PENDING)."""
    fetch = getattr(browser, "fetch_alpha_check", None)
    if not callable(fetch):
        return False
    try:
        checks = fetch(alpha_id)
    except Exception:
        return False
    if checks is None:
        checks = {}
    if not isinstance(checks, dict):
        return False
    check = checks.get("SELF_CORRELATION")
    if check is None:
        return True
    return isinstance(check, dict) and str(check.get("result", "")).upper() == "PENDING"


def _platform_reading(browser: Any, alpha_id: str) -> SelfCorrelationReading | None:
    fetch = getattr(browser, "fetch_alpha_check", None)
    if not callable(fetch):
        return None
    try:
        check = (fetch(alpha_id) or {}).get("SELF_CORRELATION") or {}
    except Exception as exc:
        logger.warning(
            "Platform self-correlation check failed for %s: %s", alpha_id, exc
        )
        return None
    result = str(check.get("result", "")).upper()
    value = check.get("value")
    if result not in ("PASS", "FAIL") or not isinstance(value, (int, float)):
        return None
    return SelfCorrelationReading(
        value=float(value), passed=result == "PASS", source="PLATFORM"
    )


def apply_self_correlation(
    decision: EvaluationDecision, reading: SelfCorrelationReading
) -> EvaluationDecision:
    """Record the reading on the scorecard and reject the decision when it fails."""
    if reading.value is None:
        return decision
    scorecard = {**(decision.scorecard or {}), "self_correlation": reading.value}
    if reading.passed is False:
        return decision.model_copy(
            update={
                "passed": False,
                "scorecard": scorecard,
                "self_correlation_source": reading.source,
                "rejection_reasons": [
                    *decision.rejection_reasons,
                    f"{_FAIL_REASON} (score={reading.value}, source={reading.source})",
                ],
            }
        )
    return decision.model_copy(
        update={"scorecard": scorecard, "self_correlation_source": reading.source}
    )


def gate_self_correlation(
    decision: EvaluationDecision,
    browser: Any,
    alpha_id: str | None,
    policy_limit: float | None,
) -> tuple[EvaluationDecision, SelfCorrelationReading | None]:
    """Gate a passing decision on self-correlation; non-passing decisions are untouched.

    The limit is the policy's ``max_self_correlation`` or, when the policy sets none, the
    runtime ``evaluation_max_correlation``.
    """
    if not decision.passed or not alpha_id or browser is None:
        return decision, None
    limit = policy_limit
    if limit is None:
        limit = getattr(
            getattr(browser, "settings", None), "evaluation_max_correlation", None
        )
    if not isinstance(limit, (int, float)):
        limit = Settings.model_fields["evaluation_max_correlation"].default
    reading = read_self_correlation(browser, alpha_id, float(limit))
    return apply_self_correlation(decision, reading), reading
