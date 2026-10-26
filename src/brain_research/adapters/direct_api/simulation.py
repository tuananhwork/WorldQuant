"""Simulation settings normalization, metric parsing, and safety checks."""

from __future__ import annotations

import logging
from typing import Any

from brain_research.config import Settings
from brain_research.domain.models_execution import normalize_metric_sets

logger = logging.getLogger(__name__)

DEFAULT_WQB_SETTINGS: dict[str, Any] = {
    "instrumentType": "EQUITY",
    "region": "USA",
    "universe": "TOP3000",
    "delay": 1,
    "decay": 6,
    "neutralization": "SUBINDUSTRY",
    "truncation": 0.05,
    "pasteurization": "ON",
    "unitHandling": "VERIFY",
    "nanHandling": "OFF",
    "maxTrade": "OFF",
    "maxPosition": "OFF",
    "language": "FASTEXPR",
    "visualization": False,
}


def _normalize_settings(
    settings: dict[str, Any] | None,
    app_settings: Settings | None = None,
) -> dict[str, Any]:
    if app_settings is not None:
        matrix_profile = (
            app_settings.wqb_simulation_matrix[0]
            if app_settings.wqb_simulation_matrix
            else {}
        )
        defaults = {
            "instrumentType": matrix_profile.get("instrumentType", "EQUITY"),
            "region": matrix_profile.get("region", "USA"),
            "universe": matrix_profile.get("universe", "TOP3000"),
            "delay": int(matrix_profile.get("delay", 1)),
            "decay": int(matrix_profile.get("decay", app_settings.wqb_default_decay)),
            "neutralization": matrix_profile.get("neutralization", "SUBINDUSTRY"),
            "truncation": float(
                matrix_profile.get("truncation", app_settings.wqb_default_truncation)
            ),
            "pasteurization": app_settings.wqb_default_pasteurization,
            "unitHandling": app_settings.wqb_default_unit_handling,
            "nanHandling": app_settings.wqb_default_nan_handling,
            "maxTrade": app_settings.wqb_default_max_trade,
            "maxPosition": app_settings.wqb_default_max_position,
            "language": "FASTEXPR",
            "visualization": False,
        }
    else:
        defaults = DEFAULT_WQB_SETTINGS
    merged = dict(defaults)
    if not settings:
        return merged
    for key, value in settings.items():
        if key in ("delay", "decay"):
            try:
                merged[key] = int(value)
            except ValueError, TypeError:
                merged[key] = value
        elif key == "truncation":
            try:
                merged[key] = float(value)
            except ValueError, TypeError:
                merged[key] = value
        elif key == "visualization":
            if isinstance(value, str):
                merged[key] = value.lower() in ("true", "1", "yes")
            else:
                merged[key] = bool(value)
        elif key in ("region", "universe"):
            merged[key] = str(value) if value is not None else value
        else:
            merged[key] = value
    if "region" in settings and settings["region"] is not None:
        merged["region"] = str(settings["region"])
    if "universe" in settings and settings["universe"] is not None:
        merged["universe"] = str(settings["universe"])

    allowed_wqb_keys = {
        "instrumentType",
        "region",
        "universe",
        "delay",
        "decay",
        "neutralization",
        "truncation",
        "pasteurization",
        "unitHandling",
        "nanHandling",
        "maxTrade",
        "maxPosition",
        "language",
        "visualization",
    }
    clean_merged = {k: v for k, v in merged.items() if k in allowed_wqb_keys}
    return clean_merged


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
