"""Tracing summary helpers: _safe_get, _safe_dict, _enum_value, _last_event_payload and related definitions."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from brain_research.domain.run_state import GraphState

logger = logging.getLogger(__name__)


def _safe_get(data: Any, key: str, default: Any = None) -> Any:
    if data is None:
        return default
    if isinstance(data, dict):
        val = data.get(key, default)
    elif hasattr(data, key):
        val = getattr(data, key, default)
    elif hasattr(data, "get"):
        val = data.get(key, default)
    else:
        return default
    return default if val is None else val


def _safe_dict(data: Any, key: str | None = None) -> dict[str, Any]:
    target = _safe_get(data, key) if key is not None else data
    if target is None:
        return {}
    if isinstance(target, dict):
        return target
    if hasattr(target, "model_dump"):
        try:
            dumped = target.model_dump(mode="json")
            if isinstance(dumped, dict):
                return dumped
        except Exception:
            logger.debug("Suppressed exception in _safe_dict()", exc_info=True)
            pass
    if hasattr(target, "__dict__"):
        return {k: v for k, v in target.__dict__.items() if not k.startswith("_")}
    return {}


def _enum_value(value: Any) -> Any:
    """Return a stable primitive for enum-like values in trace payloads."""
    return getattr(value, "value", value)


def _last_event_payload(state: GraphState) -> dict[str, Any]:
    """Read the latest bounded audit payload without assuming model types."""
    events = _safe_get(state, "audit_events", []) or []
    if not isinstance(events, list) or not events:
        return {}
    event = events[-1]
    payload = _safe_get(event, "payload", {})
    return payload if isinstance(payload, dict) else {}


def _metric_set_summary(simulation: dict[str, Any]) -> dict[str, Any]:
    """Summarize metric partitions while preserving their provenance semantics."""
    metric_sets = simulation.get("metric_sets") or {}
    if not isinstance(metric_sets, dict):
        metric_sets = {}
    return {
        "names": sorted(str(name) for name in metric_sets),
        "has_train": bool(metric_sets.get("train") or metric_sets.get("is")),
        "has_test": bool(metric_sets.get("test") or metric_sets.get("os")),
        "holdout_is_derived": bool(simulation.get("holdout_is_derived", False)),
    }


def _diagnostic_summary(report: dict[str, Any]) -> dict[str, Any] | None:
    """Keep diagnostic lineage useful without emitting the full report text."""
    if not report:
        return None
    subperiod = _safe_dict(report, "subperiod_performance")
    return {
        "candidate_id": report.get("candidate_id"),
        "fault_culprit": report.get("fault_culprit"),
        "fault_reason": report.get("fault_reason"),
        "root_cause_attribution": report.get("root_cause_attribution"),
        "stability_flag": report.get("stability_flag"),
        "actionable_prescription": report.get("actionable_prescription"),
        "sub_component_count": len(report.get("sub_components") or []),
        "component_attribution_count": len(report.get("component_attributions") or []),
        "subperiod": {
            "stability_flag": subperiod.get("stability_flag"),
            "decay_rate": subperiod.get("decay_rate"),
            "positive_years_ratio": subperiod.get("positive_years_ratio"),
        }
        if subperiod
        else None,
    }
