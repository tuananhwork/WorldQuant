"""Unit tests for TransformationLibrary and metric-guided refinement."""

from brain_research.domain.alpha import ExpressionCompiler, default_catalog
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


def test_exact_decay_replacement_whitespace_and_nested():
    lib = TransformationLibrary(default_catalog())

    # Whitespace exact decay replacement
    expr1 = "ts_decay_linear( close , 5 )"
    tuned1 = lib.apply_decay_tuning(expr1, 10)
    assert tuned1 == "ts_decay_linear(close,10)"

    # Nested calls
    expr2 = "group_neutralize(ts_decay_linear(close, 5), subindustry)"
    tuned2 = lib.apply_decay_tuning(expr2, 10)
    assert tuned2 == "group_neutralize(ts_decay_linear(close,10),subindustry)"


def test_volume_volatility_no_double_wrap():
    lib = TransformationLibrary(default_catalog())
    expr = "group_neutralize(ts_decay_linear(close, 5), subindustry)"

    v1 = lib.apply_volume_weighting(expr, 5)
    v2 = lib.apply_volume_weighting(v1, 5)
    # Re-applying should not double wrap volume weighting
    assert v2 == v1

    vol1 = lib.apply_volatility_normalization(expr, 20)
    vol2 = lib.apply_volatility_normalization(vol1, 20)
    # Re-applying should not double wrap volatility normalization
    assert vol2 == vol1


def test_all_transformations_compiler_valid():
    cat = default_catalog()
    lib = TransformationLibrary(cat)
    compiler = ExpressionCompiler(cat)
    expr = "group_neutralize(ts_decay_linear(close, 5), subindustry)"

    for fn in [
        lambda e: lib.apply_decay_tuning(e, 12),
        lambda e: lib.apply_double_rank(e, "ts_rank(volume, 5)"),
        lambda e: lib.apply_volume_weighting(e, 10),
        lambda e: lib.apply_volatility_normalization(e, 15),
    ]:
        res = fn(expr)
        val = compiler.validate(res)
        assert val.valid, f"Transformed expression {res} was invalid: {val.errors}"
