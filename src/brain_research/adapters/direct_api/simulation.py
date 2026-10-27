"""Simulation settings normalization, metric parsing, and safety checks."""

from __future__ import annotations

import logging
from typing import Any

from brain_research.domain.models_execution import normalize_metric_sets

logger = logging.getLogger(__name__)


def _finite_metrics(value: object) -> dict[str, float]:
    if not isinstance(value, dict):
        return {}
    result: dict[str, float] = {}
    for key, item in value.items():
        if (
            isinstance(key, str)
            and isinstance(item, (int, float))
            and not isinstance(item, bool)
        ):
            result[key] = float(item)
    return result


def _metric_sets(value: object) -> dict[str, dict[str, float]]:
    if not isinstance(value, dict):
        return {}
    _, clean_sets = normalize_metric_sets(metric_sets=value)
    return clean_sets


def _safe_checks(value: object) -> list[dict[str, Any]]:
    if not isinstance(value, list):
        return []
    checks: list[dict[str, Any]] = []
    for check in value:
        if not isinstance(check, dict):
            continue
        safe = {
            k: v
            for k, v in check.items()
            if isinstance(k, str)
            and (isinstance(v, (str, int, float, bool)) or v is None)
        }
        checks.append(safe)
    return checks
