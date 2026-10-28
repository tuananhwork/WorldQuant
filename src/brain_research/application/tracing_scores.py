"""One place that publishes a candidate's evaluation as Langfuse scores.

Every evaluation path (main batch evaluation, single evaluation, optimizer
variants) calls :func:`record_candidate_scores`, so score names, data types and
metadata stay identical across stages and each candidate is scored exactly once
per stage.
"""

from __future__ import annotations

import logging
from typing import Any, Mapping

from brain_research.application.tracing_core import LangfuseTracer
from brain_research.application.tracing_names import (
    SCORE_COMPOSITE,
    SCORE_FITNESS,
    SCORE_MARGIN,
    SCORE_MAX_DRAWDOWN,
    SCORE_PRIMARY_FAILURE,
    SCORE_RETURNS,
    SCORE_SELF_CORRELATION,
    SCORE_SHARPE,
    SCORE_TURNOVER,
    SCORE_VERDICT,
    stage_score_name,
)

logger = logging.getLogger(__name__)

# (score name, metric keys tried in order)
_METRIC_SCORES: tuple[tuple[str, tuple[str, ...]], ...] = (
    (SCORE_SHARPE, ("sharpe",)),
    (SCORE_FITNESS, ("fitness",)),
    (SCORE_TURNOVER, ("turnover",)),
    (SCORE_MARGIN, ("margin",)),
    (SCORE_MAX_DRAWDOWN, ("max_drawdown", "drawdown", "draw_down")),
    (SCORE_RETURNS, ("returns",)),
)


def _as_float(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        return float(value)
    except TypeError, ValueError:
        return None


def record_candidate_scores(
    *,
    stage: str,
    candidate_id: str,
    passed: bool,
    metrics: Mapping[str, Any] | None,
    trace_id: str | None,
    observation_id: str | None,
    rejection_reasons: list[str] | None = None,
    composite_score: float | None = None,
    self_correlation: float | None = None,
    extra_metadata: Mapping[str, Any] | None = None,
) -> None:
    """Publish verdict, metrics and failure reason of one evaluated candidate.

    Scores are skipped (never sent to a guessed trace) when ``trace_id`` is unknown.
    """
    if not trace_id:
        return
    metadata: dict[str, Any] = {
        "candidate_id": candidate_id,
        "stage": stage,
        **(extra_metadata or {}),
    }

    def record(name: str, value: float | str, data_type: str) -> None:
        LangfuseTracer.record_score(
            name=stage_score_name(stage, name),
            value=value,
            data_type=data_type,
            metadata=metadata,
            comment=candidate_id,
            trace_id=trace_id,
            observation_id=observation_id,
        )

    try:
        record(SCORE_VERDICT, "PASSED" if passed else "REJECTED", "CATEGORICAL")
        source = metrics or {}
        for score_name, keys in _METRIC_SCORES:
            value = next(
                (v for v in (_as_float(source.get(k)) for k in keys) if v is not None),
                None,
            )
            if value is not None:
                record(score_name, value, "NUMERIC")
        composite = _as_float(composite_score)
        if composite is not None:
            record(SCORE_COMPOSITE, composite, "NUMERIC")
        self_corr = _as_float(self_correlation)
        if self_corr is not None:
            record(SCORE_SELF_CORRELATION, self_corr, "NUMERIC")
        if not passed and rejection_reasons:
            record(SCORE_PRIMARY_FAILURE, str(rejection_reasons[0]), "CATEGORICAL")
    except Exception:
        logger.debug("Suppressed exception in record_candidate_scores()", exc_info=True)


def _fmt(value: Any, pattern: str) -> str | None:
    number = _as_float(value)
    return pattern.format(number) if number is not None else None


def verdict_status(
    candidate_id: str,
    passed: bool,
    metrics: Mapping[str, Any] | None,
    rejection_reasons: list[str] | None = None,
) -> dict[str, Any]:
    """``level``/``status_message`` kwargs so the trace tree shows the verdict at a glance.

    Rejections are ``WARNING`` (yellow in the Langfuse tree); passes keep the default level.
    """
    source = metrics or {}
    figures = [
        text
        for text in (
            _fmt(source.get("sharpe"), "sharpe={:.2f}"),
            _fmt(source.get("fitness"), "fit={:.2f}"),
            _fmt(source.get("turnover"), "to={:.1%}"),
        )
        if text
    ]
    verdict = "PASSED" if passed else "REJECTED"
    message = f"{verdict} {candidate_id}"
    if not passed and rejection_reasons:
        message += f": {', '.join(str(r) for r in rejection_reasons[:2])}"
    if figures:
        message += f" | {' '.join(figures)}"
    status: dict[str, Any] = {"status_message": message[:240]}
    if not passed:
        status["level"] = "WARNING"
    return status


def simulation_status(
    candidate_id: str,
    status: str,
    *,
    alpha_id: str | None = None,
    error_code: str | None = None,
    checks: list[dict[str, Any]] | None = None,
    cached: bool = False,
) -> dict[str, Any]:
    """``level``/``status_message`` kwargs for a platform simulation span.

    Failed simulations are ``ERROR``; cache hits are ``DEBUG``; failing platform
    checks (e.g. ``CONCENTRATED_WEIGHT``) are named in the message.
    """
    message = f"{status} {candidate_id}"
    if alpha_id:
        message += f" alpha={alpha_id}"
    if error_code:
        message += f": {error_code}"
    failed = [
        str(check.get("name", "UNKNOWN"))
        for check in checks or []
        if isinstance(check, dict)
        and str(check.get("result", check.get("status", ""))).upper()
        in {"FAIL", "FAILED"}
    ]
    if failed:
        message += f" | FAIL: {', '.join(failed[:4])}"
    if cached:
        message += " (cached)"
    out: dict[str, Any] = {"status_message": message[:240]}
    if status != "SUCCEEDED":
        out["level"] = "ERROR"
    elif cached:
        out["level"] = "DEBUG"
    return out


_TOOL_RESULT_PREVIEW = 10


def tool_result_status(result: Any) -> dict[str, Any]:
    """Bounded ``output`` plus ``level``/``status_message`` for an agent tool observation."""
    if isinstance(result, dict) and "error" in result:
        return {
            "output": result,
            "level": "WARNING",
            "status_message": str(result["error"])[:240],
        }
    if isinstance(result, list):
        return {
            "output": {
                "result_count": len(result),
                "results": result[:_TOOL_RESULT_PREVIEW],
            },
            "status_message": f"{len(result)} results",
        }
    return {"output": result}
