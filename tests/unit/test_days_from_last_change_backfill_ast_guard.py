"""Tests verifying AST Preflight Validator rejects days_from_last_change on ts_backfill (ADR-208)."""

from __future__ import annotations

from brain_research.application.ast_validator import StrictAstPreflightValidator
from brain_research.domain.alpha import default_catalog


def test_validator_rejects_days_from_last_change_wrapping_backfill() -> None:
    """Verify that days_from_last_change wrapping ts_backfill is rejected to avoid 300s platform timeouts."""
    catalog = default_catalog()
    validator = StrictAstPreflightValidator(catalog)

    # Nested change tracking and backfill can exceed the simulation time budget.
    bad_expr = "group_neutralize(ts_decay_linear(add(rank(ts_zscore(implied_volatility_call_30, 20)), rank(days_from_last_change(ts_backfill(anl4_fs_detail_estimates_basic_af_v4_nd_eps_mean, 60)))), 10), subindustry)"
    is_valid, errors = validator.validate_expression(bad_expr)

    assert not is_valid
    assert any(
        "INVALID_OPERATOR_COMPOSITION" in err or "days_from_last_change" in err
        for err in errors
    )


def test_validator_permits_days_from_last_change_on_raw_field() -> None:
    """Verify that days_from_last_change on raw discrete fields remains valid."""
    catalog = default_catalog()
    validator = StrictAstPreflightValidator(catalog)

    valid_expr = "group_neutralize(ts_decay_linear(add(rank(ts_zscore(implied_volatility_call_30, 20)), rank(days_from_last_change(anl4_fs_detail_estimates_basic_af_v4_nd_eps_mean))), 10), subindustry)"
    is_valid, errors = validator.validate_expression(valid_expr)

    assert is_valid
    assert len(errors) == 0
