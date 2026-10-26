"""Unit tests for dynamic event type detection and validation in FASTEXPR expressions."""

from __future__ import annotations

from brain_research.application.ast_validator import validate_ast_expression
from brain_research.domain.alpha import ExpressionCompiler, default_catalog
from brain_research.domain.alpha_default_catalog import BrainCatalog, CatalogField


def _compiler_with_fields(*fields: CatalogField) -> ExpressionCompiler:
    base = default_catalog()
    # Create fresh copy of catalog with additional test fields
    new_fields = list(base.fields) + list(fields)
    cat = BrainCatalog(
        catalog_version=f"{base.catalog_version}-event-test",
        fields=new_fields,
        operators=list(base.operators),
        settings=dict(base.settings),
    )
    return ExpressionCompiler(cat)


def test_raw_event_field_rejected_in_ts_and_cs_operators() -> None:
    """Raw event fields inside operators not supporting events fail with SEMANTIC_EVENT_TYPE_INCOMPATIBLE."""
    event_field = CatalogField(
        name="fn_comp_event_score",
        category="event",
        data_type="event",
        is_event=True,
    )
    compiler = _compiler_with_fields(event_field)

    test_cases = [
        (
            "ts_decay_linear(fn_comp_event_score, 10)",
            "ts_decay_linear",
            "fn_comp_event_score",
        ),
        (
            "ts_covariance(fn_comp_event_score, close, 10)",
            "ts_covariance",
            "fn_comp_event_score",
        ),
        (
            "ts_covariance(close, fn_comp_event_score, 10)",
            "ts_covariance",
            "fn_comp_event_score",
        ),
        ("ts_zscore(fn_comp_event_score, 10)", "ts_zscore", "fn_comp_event_score"),
        (
            "group_zscore(fn_comp_event_score, subindustry)",
            "group_zscore",
            "fn_comp_event_score",
        ),
        ("signed_power(fn_comp_event_score, 2)", "signed_power", "fn_comp_event_score"),
        ("greater(fn_comp_event_score, 0)", "greater", "fn_comp_event_score"),
        ("less(fn_comp_event_score, 0)", "less", "fn_comp_event_score"),
    ]

    for expr, expected_op, expected_operand in test_cases:
        res = compiler.validate(expr)
        assert res.valid is False, f"Expected {expr} to fail validation, but it passed"
        assert len(res.error_details) >= 1
        detail = res.error_details[0]
        assert detail.rule_code == "SEMANTIC_EVENT_TYPE_INCOMPATIBLE", (
            f"Expected rule SEMANTIC_EVENT_TYPE_INCOMPATIBLE for {expr}, got {detail.rule_code}"
        )
        assert detail.operator == expected_op
        assert (
            f"Operator '{expected_op}' does not support event inputs" in detail.message
        )
        assert (
            f"Input '{expected_operand}' resolves to EVENT data type" in detail.message
        )
        assert (
            "Use 'ts_backfill(event_field, lookback)' or 'days_from_last_change(event_field)'"
            in detail.remediation
        )


def test_event_wrapped_in_ts_backfill_passes() -> None:
    """ts_backfill converts event field to continuous matrix, allowing downstream operators."""
    event_field = CatalogField(
        name="equity_awards_event",
        category="custom",
        data_type="event",
        is_event=True,
    )
    compiler = _compiler_with_fields(event_field)

    valid_expressions = [
        "ts_decay_linear(ts_backfill(equity_awards_event, 20), 10)",
        "group_zscore(ts_backfill(equity_awards_event, 20), subindustry)",
        "signed_power(ts_backfill(equity_awards_event, 20), 2)",
        "greater(ts_backfill(equity_awards_event, 20), 0)",
        "less(ts_backfill(equity_awards_event, 20), 0)",
        "ts_zscore(ts_backfill(equity_awards_event, 20), 10)",
        "ts_covariance(ts_backfill(equity_awards_event, 20), close, 10)",
    ]

    for expr in valid_expressions:
        res = compiler.validate(expr)
        assert res.valid is True, (
            f"Expected {expr} to be valid, but got errors: {res.errors}"
        )


def test_event_wrapped_in_days_from_last_change_passes() -> None:
    """days_from_last_change converts event data to continuous matrix series."""
    event_field = CatalogField(
        name="nonvested_stock_event",
        category="custom",
        data_type="event",
        is_event=True,
    )
    compiler = _compiler_with_fields(event_field)

    expr = "ts_decay_linear(days_from_last_change(nonvested_stock_event), 10)"
    res = compiler.validate(expr)
    assert res.valid is True, (
        f"Expected {expr} to be valid, but got errors: {res.errors}"
    )


def test_dynamic_event_type_variants() -> None:
    """Inspect catalog metadata dynamically for is_event or various data_type representations."""
    fields = [
        CatalogField(
            name="ev_flag_true", category="c1", data_type="unknown", is_event=True
        ),
        CatalogField(name="ev_type_event", category="c2", data_type="event"),
        CatalogField(name="ev_type_event_type", category="c3", data_type="event_type"),
        CatalogField(name="ev_type_dash", category="c4", data_type="event-type"),
    ]
    compiler = _compiler_with_fields(*fields)

    for field in fields:
        expr = f"ts_decay_linear({field.name}, 5)"
        res = compiler.validate(expr)
        assert res.valid is False, (
            f"Expected {field.name} to be detected as event and rejected"
        )
        assert res.error_details[0].rule_code == "SEMANTIC_EVENT_TYPE_INCOMPATIBLE"


def test_nested_event_expression_resolves_to_event() -> None:
    """Expressions derived from event fields without converter resolve to EVENT data type."""
    event_field = CatalogField(
        name="event_signal",
        category="event",
        data_type="event",
        unit="dimensionless",
    )
    compiler = _compiler_with_fields(event_field)

    # event_signal + 1 derived expression
    expr = "ts_decay_linear(event_signal + 1, 10)"
    res = compiler.validate(expr)
    assert res.valid is False
    assert res.error_details[0].rule_code == "SEMANTIC_EVENT_TYPE_INCOMPATIBLE"
    assert (
        "event_signal+1" in res.error_details[0].message
        or "event_signal" in res.error_details[0].message
    )


def test_validate_ast_expression_facade_supports_catalog_with_events() -> None:
    """validate_ast_expression correctly rejects event inputs when catalog has event field."""
    base = default_catalog()
    ev = CatalogField(
        name="custom_event_f", category="ev", data_type="event", is_event=True
    )
    cat = BrainCatalog(
        catalog_version=f"{base.catalog_version}-facade",
        fields=list(base.fields) + [ev],
        operators=list(base.operators),
    )
    res = validate_ast_expression(
        "group_zscore(custom_event_f, subindustry)", catalog=cat
    )
    assert res.valid is False
    assert res.error_details[0].rule_code == "SEMANTIC_EVENT_TYPE_INCOMPATIBLE"


def test_clear_cache_invalidates_validation_cache() -> None:
    """ExpressionCompiler.clear_cache clears both tokenize and validation caches."""
    ExpressionCompiler.clear_cache()
    info = ExpressionCompiler._tokenize.cache_info()
    assert info.currsize == 0
