"""Single resolution point for evaluation-policy thresholds.

Callers must not repeat ``policy.x or settings.y or <literal>`` chains: the
literal drifts from ``Settings`` defaults and ``or`` silently discards a valid
``0.0`` threshold. Resolution order is the active ``EvaluationPolicy`` value,
then the ``Settings`` value, then the ``Settings`` field default.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from brain_research.config import Settings, load_settings

_THRESHOLD_ENV_NAMES = (
    "EVALUATION_MIN_SHARPE",
    "EVALUATION_MIN_FITNESS",
    "EVALUATION_MAX_TURNOVER",
    "EVALUATION_MIN_TURNOVER",
    "ALPHA_INVERSION_MAX_SHARPE",
)
# Exploration band around the policy limits used only to spend research budget.
PROMISING_MARGIN = 0.05
_DOTENV = Path(".env")
_cached_defaults: tuple[tuple[object, ...], PolicyThresholds] | None = None


@dataclass(frozen=True)
class PolicyThresholds:
    min_sharpe: float
    min_fitness: float
    max_turnover: float
    min_turnover: float
    inversion_max_sharpe: float

    @property
    def promising_sharpe(self) -> float:
        """Permissive exploration floor just below the policy Sharpe minimum."""
        return self.min_sharpe - PROMISING_MARGIN

    @property
    def promising_turnover(self) -> float:
        """Permissive exploration ceiling just above the policy turnover limit."""
        return self.max_turnover + PROMISING_MARGIN


def _pick(policy: Any, settings: Any, policy_attr: str, setting_attr: str) -> float:
    policy_value = getattr(policy, policy_attr, None) if policy is not None else None
    if policy_value is not None:
        return float(policy_value)
    setting_value = getattr(settings, setting_attr, None)
    if setting_value is not None:
        return float(setting_value)
    return float(Settings.model_fields[setting_attr].get_default())


def resolve_policy_thresholds(
    policy: Any | None = None, settings: Any | None = None
) -> PolicyThresholds:
    """Resolve Sharpe/Fitness/Turnover thresholds for ``policy`` against ``settings``."""
    if settings is None and policy is None:
        return _default_thresholds()
    active_settings = settings if settings is not None else load_settings()
    return _build(policy, active_settings)


def _default_thresholds() -> PolicyThresholds:
    """Settings-only thresholds, cached because Settings() parsing is too slow for hot paths."""
    global _cached_defaults
    try:
        dotenv_mtime = _DOTENV.stat().st_mtime_ns
    except OSError:
        dotenv_mtime = None
    key = (*(os.environ.get(name) for name in _THRESHOLD_ENV_NAMES), dotenv_mtime)
    if _cached_defaults is None or _cached_defaults[0] != key:
        _cached_defaults = (key, _build(None, load_settings()))
    return _cached_defaults[1]


def _build(policy: Any | None, active_settings: Any) -> PolicyThresholds:
    return PolicyThresholds(
        min_sharpe=_pick(
            policy, active_settings, "min_sharpe", "evaluation_min_sharpe"
        ),
        min_fitness=_pick(
            policy, active_settings, "min_fitness", "evaluation_min_fitness"
        ),
        max_turnover=_pick(
            policy, active_settings, "max_turnover", "evaluation_max_turnover"
        ),
        min_turnover=_pick(
            policy, active_settings, "min_turnover", "evaluation_min_turnover"
        ),
        inversion_max_sharpe=_pick(
            policy,
            active_settings,
            "inversion_max_sharpe",
            "alpha_inversion_max_sharpe",
        ),
    )
