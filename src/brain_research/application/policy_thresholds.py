"""Single resolution point for evaluation-policy thresholds.

Callers must not repeat ``policy.x or settings.y or <literal>`` chains: the
literal drifts from ``Settings`` defaults and ``or`` silently discards a valid
``0.0`` threshold. Resolution order is the active ``EvaluationPolicy`` value,
then the ``Settings`` value, then the ``Settings`` field default.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from brain_research.config import Settings, load_settings


@dataclass(frozen=True)
class PolicyThresholds:
    min_sharpe: float
    min_fitness: float
    max_turnover: float
    min_turnover: float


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
    active_settings = settings if settings is not None else load_settings()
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
    )
