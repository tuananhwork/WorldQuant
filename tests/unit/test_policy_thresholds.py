from __future__ import annotations

import pytest

from brain_research.config import Settings
from brain_research.domain.evaluation_submission import EvaluationPolicy
from brain_research.domain.policy_thresholds import resolve_policy_thresholds


def test_policy_values_take_precedence_over_settings() -> None:
    policy = EvaluationPolicy(
        version="p", min_sharpe=2.0, min_fitness=1.5, max_turnover=0.4
    )
    result = resolve_policy_thresholds(policy, Settings())
    assert (result.min_sharpe, result.min_fitness, result.max_turnover) == (
        2.0,
        1.5,
        0.4,
    )


def test_absent_policy_values_fall_back_to_settings() -> None:
    settings = Settings(evaluation_min_sharpe=1.6, evaluation_max_turnover=0.5)
    result = resolve_policy_thresholds(EvaluationPolicy(version="p"), settings)
    assert result.min_sharpe == 1.6
    assert result.max_turnover == 0.5
    assert result.min_fitness == settings.evaluation_min_fitness


def test_zero_policy_threshold_is_not_discarded() -> None:
    policy = EvaluationPolicy(version="p", min_turnover=0.0)
    assert resolve_policy_thresholds(policy, Settings()).min_turnover == 0.0


def test_none_settings_value_uses_settings_field_default() -> None:
    settings = Settings(evaluation_min_sharpe=None)
    expected = Settings.model_fields["evaluation_min_sharpe"].get_default()
    assert resolve_policy_thresholds(None, settings).min_sharpe == expected


def test_default_resolution_tracks_environment_changes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    default = Settings.model_fields["evaluation_min_sharpe"].get_default()
    monkeypatch.delenv("EVALUATION_MIN_SHARPE", raising=False)
    assert resolve_policy_thresholds().min_sharpe == default

    monkeypatch.setenv("EVALUATION_MIN_SHARPE", "1.7")
    assert resolve_policy_thresholds().min_sharpe == 1.7

    monkeypatch.delenv("EVALUATION_MIN_SHARPE")
    assert resolve_policy_thresholds().min_sharpe == default
