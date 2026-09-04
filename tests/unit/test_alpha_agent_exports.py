"""Focused unit tests for exported functions and legacy taxonomy in alpha_agent."""

from __future__ import annotations

from unittest.mock import patch

from brain_research.agents.alpha_agent import (
    FUNDAMENTAL_TAXONOMY,
    generate_taxonomy_expressions,
    generate_technical_drivers,
)
from brain_research.application.generation import CrossDatasetPairingEngine
from brain_research.domain.alpha import default_catalog


def test_generate_technical_drivers_defaults_to_empty() -> None:
    """generate_technical_drivers returns [] by default with no fixed formulas."""
    assert generate_technical_drivers() == []
    assert generate_technical_drivers(10) == []
    assert generate_technical_drivers(n=20) == []
    assert generate_technical_drivers(catalog=default_catalog()) == []
    assert generate_technical_drivers(10, catalog=default_catalog()) == []


def test_generate_technical_drivers_accepts_explicit_signals() -> None:
    """generate_technical_drivers accepts explicit signals without synthesizing fixed formulas."""
    explicit = ["ts_corr(close, volume, 10)", "divide(close, open)"]
    assert generate_technical_drivers(signals=explicit) == explicit
    assert generate_technical_drivers(explicit) == explicit
    assert generate_technical_drivers(10, signals=explicit) == explicit

    # Deduplication
    with_dupes = ["close", "close", "returns"]
    assert generate_technical_drivers(signals=with_dupes) == ["close", "returns"]


def test_generate_technical_drivers_validates_against_catalog() -> None:
    """generate_technical_drivers applies explicit catalog validation when catalog is supplied."""
    catalog = default_catalog()
    mixed_signals = [
        "ts_corr(close, volume, 10)",
        "invalid_operator_xyz(close)",
        "divide(close, open)",
        "non_existent_field_12345",
    ]
    validated = generate_technical_drivers(signals=mixed_signals, catalog=catalog)
    assert validated == ["ts_corr(close, volume, 10)", "divide(close, open)"]

    # Positional invocation with catalog
    validated_pos = generate_technical_drivers(mixed_signals, catalog)
    assert validated_pos == ["ts_corr(close, volume, 10)", "divide(close, open)"]


def test_generate_taxonomy_expressions_defaults_to_empty() -> None:
    """generate_taxonomy_expressions returns [] by default and does not call CrossDatasetPairingEngine."""
    with patch.object(
        CrossDatasetPairingEngine, "generate_paired_expressions"
    ) as mock_pairing:
        assert generate_taxonomy_expressions() == []
        assert generate_taxonomy_expressions(default_catalog()) == []
        mock_pairing.assert_not_called()


def test_generate_taxonomy_expressions_explicit_expressions() -> None:
    """generate_taxonomy_expressions accepts explicit expressions and validates against catalog."""
    catalog = default_catalog()
    valid_exprs = [
        "divide(liabilities, assets)",
        "divide(cashflow_op, assets)",
    ]
    # Without catalog
    assert generate_taxonomy_expressions(expressions=valid_exprs) == valid_exprs
    assert generate_taxonomy_expressions(valid_exprs) == valid_exprs

    # With catalog validation
    mixed_exprs = [
        "divide(liabilities, assets)",
        "unknown_op(liabilities, assets)",
        "divide(fake_field_999, assets)",
    ]
    validated = generate_taxonomy_expressions(catalog, expressions=mixed_exprs)
    assert validated == ["divide(liabilities, assets)"]


def test_generate_taxonomy_expressions_explicit_paired_expressions() -> None:
    """generate_taxonomy_expressions accepts explicit paired expressions."""
    catalog = default_catalog()
    paired = ["divide(inventory, equity)"]
    res = generate_taxonomy_expressions(catalog, paired_expressions=paired)
    assert res == ["divide(inventory, equity)"]

    # Using paired keyword
    res_kw = generate_taxonomy_expressions(catalog, paired=paired)
    assert res_kw == ["divide(inventory, equity)"]

    # Merging expressions and paired_expressions
    exprs = ["divide(liabilities, assets)"]
    merged = generate_taxonomy_expressions(
        catalog, expressions=exprs, paired_expressions=paired
    )
    assert merged == ["divide(liabilities, assets)", "divide(inventory, equity)"]


def test_generate_taxonomy_expressions_explicit_pairing_engine_call() -> None:
    """CrossDatasetPairingEngine is only invoked when explicitly requested."""
    catalog = default_catalog()
    with patch.object(
        CrossDatasetPairingEngine,
        "generate_paired_expressions",
        return_value=["divide(sales, assets)"],
    ) as mock_pairing:
        # include_paired=True
        res = generate_taxonomy_expressions(catalog, include_paired=True)
        mock_pairing.assert_called_once_with(catalog=catalog)
        assert res == ["divide(sales, assets)"]

    with patch.object(
        CrossDatasetPairingEngine,
        "generate_paired_expressions",
        return_value=["divide(sales, assets)"],
    ) as mock_pairing:
        # call_pairing_engine=True
        res = generate_taxonomy_expressions(catalog, call_pairing_engine=True)
        mock_pairing.assert_called_once_with(catalog=catalog)
        assert res == ["divide(sales, assets)"]


def test_fundamental_taxonomy_preserved_as_legacy_data() -> None:
    """FUNDAMENTAL_TAXONOMY is preserved as legacy data for import compatibility."""
    assert "leverage_assets" in FUNDAMENTAL_TAXONOMY
    assert "cashflow_profit" in FUNDAMENTAL_TAXONOMY
    assert "efficiency_turnover" in FUNDAMENTAL_TAXONOMY

    assert len(FUNDAMENTAL_TAXONOMY["leverage_assets"]) >= 3
    assert len(FUNDAMENTAL_TAXONOMY["cashflow_profit"]) >= 4
    assert len(FUNDAMENTAL_TAXONOMY["efficiency_turnover"]) >= 3
