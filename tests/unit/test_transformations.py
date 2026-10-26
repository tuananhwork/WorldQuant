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


def test_suggest_transformations_handles_near_pass_prefixed_fitness_failure():
    lib = TransformationLibrary(default_catalog())
    expr = "group_neutralize(ts_decay_linear(divide(subtract(open, close), subtract(high, low)), 8), subindustry)"
    suggestions = lib.suggest_transformations(
        expr,
        metrics={"sharpe": 1.10, "fitness": 0.52, "turnover": 0.03},
        failure_modes=[
            "THRESHOLD_FAILED:fitness",
            "WQ_CHECK_FAILED:LOW_FITNESS",
        ],
    )
    assert suggestions
    assert any(
        item.transformation_name == "VOLATILITY_NORMALIZATION" for item in suggestions
    )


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


def test_apply_volume_weighting_plain_expression_returns_normalized_unchanged():
    lib = TransformationLibrary(default_catalog())

    # Plain field returns normalized unchanged without inventing wrappers
    res1 = lib.apply_volume_weighting("close")
    assert res1 == "close"
    assert "ts_rank(volume" not in res1
    assert "ts_decay_linear" not in res1
    assert "group_neutralize" not in res1

    # Plain expression with whitespace normalizes cleanly and stays unchanged
    res2 = lib.apply_volume_weighting("  close  ")
    assert res2 == "close"

    # Plain compound expression returns normalized unchanged
    res3 = lib.apply_volume_weighting("divide(open, close)")
    assert res3 == "divide(open,close)"

    # Plain temporal rank returns normalized unchanged
    res4 = lib.apply_volume_weighting("ts_rank(close, 10)", window=5)
    assert res4 == "ts_rank(close,10)"


def test_apply_volatility_normalization_plain_expression_returns_normalized_unchanged():
    lib = TransformationLibrary(default_catalog())

    # Plain field returns normalized unchanged without inventing wrappers
    res1 = lib.apply_volatility_normalization("close")
    assert res1 == "close"
    assert "ts_std_dev(returns" not in res1
    assert "ts_decay_linear" not in res1
    assert "group_neutralize" not in res1

    # Plain expression with whitespace normalizes cleanly and stays unchanged
    res2 = lib.apply_volatility_normalization("  close  ")
    assert res2 == "close"

    # Plain compound expression returns normalized unchanged
    res3 = lib.apply_volatility_normalization("divide(open, close)")
    assert res3 == "divide(open,close)"

    # Plain temporal rank returns normalized unchanged
    res4 = lib.apply_volatility_normalization("ts_rank(close, 10)", window=20)
    assert res4 == "ts_rank(close,10)"


def test_apply_volume_weighting_preserves_explicit_and_detected_calls():
    lib = TransformationLibrary(default_catalog())
    compiler = ExpressionCompiler(default_catalog())

    # Detected existing group call with smoothing
    expr_group_smooth = "group_neutralize(ts_decay_linear(close, 5), subindustry)"
    res_gs = lib.apply_volume_weighting(expr_group_smooth, window=5)
    assert (
        res_gs
        == "group_neutralize(ts_decay_linear(multiply(close,ts_rank(volume,5)),5),subindustry)"
    )
    assert compiler.validate(res_gs).valid

    # Detected existing group call without smoothing
    expr_group = "group_neutralize(close, subindustry)"
    res_g = lib.apply_volume_weighting(expr_group, window=5)
    assert (
        res_g
        == "group_neutralize(ts_decay_linear(multiply(close,ts_rank(volume,5)),5),subindustry)"
    )
    assert compiler.validate(res_g).valid

    # Detected existing smoothing call
    expr_smooth = "ts_decay_linear(close, 5)"
    res_s = lib.apply_volume_weighting(expr_smooth, window=5)
    assert res_s == "ts_decay_linear(multiply(close,ts_rank(volume,5)),5)"
    assert compiler.validate(res_s).valid

    # Detected existing smoothing call with explicit group_op
    res_s_g = lib.apply_volume_weighting(
        expr_smooth, window=5, group_op="group_neutralize", group="subindustry"
    )
    assert (
        res_s_g
        == "group_neutralize(ts_decay_linear(multiply(close,ts_rank(volume,5)),5),subindustry)"
    )
    assert compiler.validate(res_s_g).valid

    # Plain expression with explicit smoothing configuration
    res_exp_s = lib.apply_volume_weighting(
        "close", window=5, smoothing_op="ts_decay_linear", decay=10
    )
    assert res_exp_s == "ts_decay_linear(multiply(close,ts_rank(volume,5)),10)"
    assert compiler.validate(res_exp_s).valid

    # Plain expression with explicit group configuration
    res_exp_g = lib.apply_volume_weighting(
        "close", window=5, group_op="group_neutralize", group="subindustry"
    )
    assert (
        res_exp_g == "group_neutralize(multiply(close,ts_rank(volume,5)),subindustry)"
    )
    assert compiler.validate(res_exp_g).valid

    # Plain expression with both explicit group and explicit smoothing
    res_exp_both = lib.apply_volume_weighting(
        "close",
        window=5,
        group_op="group_neutralize",
        group="subindustry",
        smoothing_op="ts_decay_linear",
        decay=8,
    )
    assert (
        res_exp_both
        == "group_neutralize(ts_decay_linear(multiply(close,ts_rank(volume,5)),8),subindustry)"
    )
    assert compiler.validate(res_exp_both).valid


def test_apply_volatility_normalization_preserves_explicit_and_detected_calls():
    lib = TransformationLibrary(default_catalog())
    compiler = ExpressionCompiler(default_catalog())

    # Detected existing group call with smoothing
    expr_group_smooth = "group_neutralize(ts_decay_linear(close, 5), subindustry)"
    res_gs = lib.apply_volatility_normalization(expr_group_smooth, window=20)
    assert (
        res_gs
        == "group_neutralize(ts_decay_linear(divide(close,ts_std_dev(returns,20)),5),subindustry)"
    )
    assert compiler.validate(res_gs).valid

    # Detected existing group call without smoothing
    expr_group = "group_neutralize(close, subindustry)"
    res_g = lib.apply_volatility_normalization(expr_group, window=20)
    assert (
        res_g
        == "group_neutralize(ts_decay_linear(divide(close,ts_std_dev(returns,20)),5),subindustry)"
    )
    assert compiler.validate(res_g).valid

    # Detected existing smoothing call
    expr_smooth = "ts_decay_linear(close, 5)"
    res_s = lib.apply_volatility_normalization(expr_smooth, window=20)
    assert res_s == "ts_decay_linear(divide(close,ts_std_dev(returns,20)),5)"
    assert compiler.validate(res_s).valid

    # Detected existing smoothing call with explicit group_op
    res_s_g = lib.apply_volatility_normalization(
        expr_smooth, window=20, group_op="group_neutralize", group="subindustry"
    )
    assert (
        res_s_g
        == "group_neutralize(ts_decay_linear(divide(close,ts_std_dev(returns,20)),5),subindustry)"
    )
    assert compiler.validate(res_s_g).valid

    # Plain expression with explicit smoothing configuration
    res_exp_s = lib.apply_volatility_normalization(
        "close", window=20, smoothing_op="ts_decay_linear", decay=10
    )
    assert res_exp_s == "ts_decay_linear(divide(close,ts_std_dev(returns,20)),10)"
    assert compiler.validate(res_exp_s).valid

    # Plain expression with explicit group configuration
    res_exp_g = lib.apply_volatility_normalization(
        "close", window=20, group_op="group_neutralize", group="subindustry"
    )
    assert (
        res_exp_g
        == "group_neutralize(divide(close,ts_std_dev(returns,20)),subindustry)"
    )
    assert compiler.validate(res_exp_g).valid

    # Plain expression with both explicit group and explicit smoothing
    res_exp_both = lib.apply_volatility_normalization(
        "close",
        window=20,
        group_op="group_neutralize",
        group="subindustry",
        smoothing_op="ts_decay_linear",
        decay=8,
    )
    assert (
        res_exp_both
        == "group_neutralize(ts_decay_linear(divide(close,ts_std_dev(returns,20)),8),subindustry)"
    )
    assert compiler.validate(res_exp_both).valid
