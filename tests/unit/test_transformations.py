"""Unit tests for TransformationLibrary and metric-guided refinement."""

from brain_research.domain.alpha import default_catalog
from brain_research.domain.transformations import TransformationLibrary


def test_apply_decay_tuning():
    lib = TransformationLibrary(default_catalog())
    expr = "group_neutralize(ts_decay_linear(rank(close), 10), subindustry)"
    tuned = lib.apply_decay_tuning(expr, 5)
    assert "5" in tuned
    assert "ts_decay_linear" in tuned


def test_apply_double_rank():
    lib = TransformationLibrary(default_catalog())
    expr = "group_neutralize(ts_decay_linear(divide(subtract(open, close), subtract(high, low)), 8), subindustry)"
    transformed = lib.apply_double_rank(expr, "ts_rank(volume, 5)")
    assert "multiply" in transformed
    assert "rank(" in transformed


def test_suggest_transformations_low_fitness():
    lib = TransformationLibrary(default_catalog())
    expr = "group_neutralize(ts_decay_linear(divide(subtract(open, close), subtract(high, low)), 8), subindustry)"
    metrics = {"sharpe": 1.5, "fitness": 0.85, "turnover": 0.28}
    suggestions = lib.suggest_transformations(
        expr, metrics=metrics, failure_modes=["LOW_FITNESS"]
    )
    assert len(suggestions) > 0
    names = [s.transformation_name for s in suggestions]
    assert "DOUBLE_RANK_VOLUME" in names or "DECAY_SMOOTHING_REDUCTION" in names
