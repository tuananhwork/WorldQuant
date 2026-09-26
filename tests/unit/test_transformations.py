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


def test_operator_perturbation_uses_catalog_without_named_family_prior() -> None:
    from brain_research.domain.alpha import BrainCatalog, CatalogField, CatalogOperator
    from brain_research.domain.transformations import ast_operator_perturbation

    catalog = BrainCatalog(
        catalog_version="custom-mutation",
        fields=[CatalogField(name="signal", category="x")],
        operators=[
            CatalogOperator(name="custom_first", min_args=1, max_args=1),
            CatalogOperator(name="custom_second", min_args=1, max_args=1),
        ],
    )
    assert ast_operator_perturbation("custom_first(signal)", catalog=catalog) == [
        "custom_second(signal)"
    ]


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


def test_exploration_jump_deterministic_first_unused_no_named_preference():
    cat = default_catalog()
    lib = TransformationLibrary(cat)
    compiler = ExpressionCompiler(cat)

    expr = "ts_rank(close, 10)"
    jump = lib.exploration_jump(expr)
    val = compiler.validate(jump)
    assert val.valid
    assert jump != expr

    # Verify deterministic first unused catalog field (adv20) is chosen with no preference for volume/sales/assets
    first_unused = sorted(cat.field_names - {"close"})[0]
    assert first_unused in jump
    assert "volume" not in jump
    assert "sales" not in jump
    assert "assets" not in jump

    # Verify no fixed operator ts_zscore, fixed window 20, 0.3, or decay fallback
    assert "ts_zscore" not in jump
    assert "0.3" not in jump
    assert "ts_decay_linear" not in jump


def test_exploration_jump_exhausted_fields_and_no_compatible_ops():
    from brain_research.domain.alpha import BrainCatalog, CatalogField, CatalogOperator

    # Catalog where all fields are used
    cat_small = BrainCatalog(
        catalog_version="v1",
        fields=[CatalogField(name="close", category="price", field_name="close")],
        operators=[
            CatalogOperator(name="add", min_args=2, max_args=2, category="Math"),
            CatalogOperator(
                name="ts_step", min_args=1, max_args=1, category="Time Series"
            ),
        ],
    )
    lib_small = TransformationLibrary(cat_small)
    # Both clean_expr and field use "close"
    res = lib_small.exploration_jump("close")
    assert res == "close"

    # Catalog with no compatible unary/time-series operator (only binary operators)
    cat_no_unary = BrainCatalog(
        catalog_version="v1",
        fields=[
            CatalogField(name="close", category="price", field_name="close"),
            CatalogField(name="open", category="price", field_name="open"),
        ],
        operators=[
            CatalogOperator(name="add", min_args=2, max_args=2, category="Math"),
            CatalogOperator(name="multiply", min_args=2, max_args=2, category="Math"),
        ],
    )
    lib_no_unary = TransformationLibrary(cat_no_unary)
    res2 = lib_no_unary.exploration_jump("close")
    assert res2 == "close"


def test_exploration_jump_explicit_field_validation_and_config():
    cat = default_catalog()
    lib = TransformationLibrary(cat)
    compiler = ExpressionCompiler(cat)

    expr = "rank(close)"
    # Explicit valid field
    valid_jump = lib.exploration_jump(expr, unexplored_field="open")
    assert compiler.validate(valid_jump).valid
    assert "open" in valid_jump

    # Explicit invalid field fails closed
    invalid_jump = lib.exploration_jump(expr, unexplored_field="not_a_real_field")
    assert invalid_jump == compiler.validate(expr).normalized_expression

    # Explicit operator and window
    configured_jump = lib.exploration_jump(
        expr, unexplored_field="open", operator="ts_mean", window=10
    )
    val_conf = compiler.validate(configured_jump)
    assert val_conf.valid
    assert "ts_mean(open,10)" in val_conf.normalized_expression
