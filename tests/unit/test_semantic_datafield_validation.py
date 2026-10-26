"""Semantic datafield and look-ahead boundary validation tests."""

from brain_research.domain.alpha import ExpressionCompiler, default_catalog
from brain_research.domain.alpha_default_catalog import CatalogField


def _compiler_with(*fields: CatalogField) -> ExpressionCompiler:
    catalog = default_catalog()
    catalog.fields.extend(fields)
    return ExpressionCompiler(catalog)


def test_confirmed_event_field_is_rejected_inside_nested_time_series_operator() -> None:
    compiler = _compiler_with(
        CatalogField(name="auction_signal", category="event", data_type="event")
    )

    validation = compiler.validate(
        "rank(ts_mean(group_rank(auction_signal, subindustry), 10))"
    )

    assert validation.valid is False
    assert validation.error_details[0].field == "auction_signal"
    assert validation.error_details[0].rule_code in {
        "SEMANTIC_TS_INPUT_TYPE",
        "SEMANTIC_EVENT_TYPE_INCOMPATIBLE",
    }
    assert validation.error_details[0].operator in {"time_series", "group_rank"}
    assert validation.error_details[0].remediation


def test_confirmed_matrix_field_passes_nested_time_series_operator() -> None:
    compiler = _compiler_with(
        CatalogField(name="matrix_signal", category="custom", data_type="matrix")
    )

    validation = compiler.validate(
        "rank(ts_mean(group_rank(matrix_signal, subindustry), 10))"
    )

    assert validation.valid is True
    assert validation.referenced_fields == ["matrix_signal", "subindustry"]


def test_unknown_metadata_does_not_invent_a_rejection() -> None:
    compiler = _compiler_with(CatalogField(name="untyped_signal", category="custom"))

    validation = compiler.validate("ts_rank(untyped_signal, 5)")

    assert validation.valid is True
    assert validation.error_details == []


def test_field_display_metadata_is_not_an_expression_token() -> None:
    compiler = _compiler_with(
        CatalogField(
            name="catalog_token",
            field_name="backend_token",
            category="custom",
            description="Friendly display name must not be accepted as syntax",
        )
    )

    assert compiler.validate("catalog_token").valid is True
    assert compiler.validate("backend_token").valid is False
    assert compiler.validate("Friendly").valid is False


def test_unsupported_horizon_emits_diagnostic() -> None:
    compiler = _compiler_with(
        CatalogField(
            name="bounded_signal",
            category="custom",
            data_type="matrix",
            supported_horizons=[5, 10],
        )
    )
    validation = compiler.validate("ts_mean(bounded_signal, 20)")
    assert validation.valid is False
    assert validation.error_details[0].rule_code == "SEMANTIC_HORIZON_UNSUPPORTED"
    assert validation.error_details[0].field == "bounded_signal"


def test_delay_bounds_emit_diagnostic() -> None:
    compiler = _compiler_with(
        CatalogField(
            name="delayed_signal",
            category="custom",
            data_type="matrix",
            min_delay=1,
            max_delay=3,
        )
    )
    validation = compiler.validate("ts_delay(delayed_signal, 4)")
    assert validation.valid is False
    assert validation.error_details[0].rule_code == "SEMANTIC_DELAY_UNSUPPORTED"


def test_unsafe_denominator_emits_diagnostic() -> None:
    compiler = _compiler_with(
        CatalogField(name="unsafe_signal", category="custom", denominator_safe=False)
    )
    validation = compiler.validate("divide(close, unsafe_signal)")
    assert validation.valid is False
    assert validation.error_details[0].rule_code == "SEMANTIC_DENOMINATOR_UNSAFE"
    assert validation.error_details[0].field == "unsafe_signal"
