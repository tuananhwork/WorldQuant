"""Unit tests for AST Validator and check_add_accumulation rule."""

from __future__ import annotations

from brain_research.application.ast_validator import (
    StrictAstPreflightValidator,
    check_add_accumulation,
)
from brain_research.ast.validator import (
    StrictAstPreflightValidator as StrictAstPreflightValidator_reexported,
)
from brain_research.ast.validator import (
    check_add_accumulation as check_add_accumulation_reexported,
)


def test_reexported_ast_validator_interface() -> None:
    """Verify brain_research.ast.validator re-exports ast_validator functions."""
    assert check_add_accumulation_reexported is check_add_accumulation
    assert StrictAstPreflightValidator_reexported is StrictAstPreflightValidator


def test_check_add_accumulation_raw_chaining_triggers_trap() -> None:
    """3 or more raw chained additions of signals must trigger ADDITIVE_ACCUMULATION_TRAP."""
    # 3 nested additions
    expr1 = "add(add(add(close, open), high), low)"
    is_trap, err = check_add_accumulation(expr1)
    assert is_trap is True
    assert err is not None
    assert "ADDITIVE_ACCUMULATION_TRAP" in err

    # 3 additions in tree
    expr2 = "add(add(close, open), add(high, low))"
    is_trap2, err2 = check_add_accumulation(expr2)
    assert is_trap2 is True
    assert err2 is not None
    assert "ADDITIVE_ACCUMULATION_TRAP" in err2


def test_check_add_accumulation_few_adds_passes() -> None:
    """Expressions with fewer than 3 add operators pass validation."""
    expr1 = "add(close, open)"
    is_trap1, err1 = check_add_accumulation(expr1)
    assert is_trap1 is False
    assert err1 is None

    expr2 = "add(close, add(high, low))"
    is_trap2, err2 = check_add_accumulation(expr2)
    assert is_trap2 is False
    assert err2 is None


def test_check_add_accumulation_safe_denominator_offset_guard_excluded() -> None:
    """add(abs(x), eps) or add(abs(x), 1) in division denominators are excluded from the trap."""
    # Single division with denominator protection
    expr1 = "divide(close, add(abs(volume), 1))"
    is_trap1, err1 = check_add_accumulation(expr1)
    assert is_trap1 is False
    assert err1 is None

    # Small float epsilon
    expr2 = "divide(close, add(abs(volume), 0.01))"
    is_trap2, err2 = check_add_accumulation(expr2)
    assert is_trap2 is False
    assert err2 is None

    # Infix slash division
    expr3 = "close / add(abs(volume), 0.001)"
    is_trap3, err3 = check_add_accumulation(expr3)
    assert is_trap3 is False
    assert err3 is None

    # Constant on left side
    expr4 = "divide(close, add(0.001, abs(volume)))"
    is_trap4, err4 = check_add_accumulation(expr4)
    assert is_trap4 is False
    assert err4 is None


def test_ping_pong_54_repair_scenario_passes() -> None:
    """Test the exact scenario from run-2be99db1:

    Combining 2 protected divisions with 1 signal addition produces 3 total 'add' operators.
    Because 2 are denominator offset guards, only 1 is accumulative addition -> must PASS.
    """
    expr = (
        "add(divide(close, add(abs(volume), 1)), divide(returns, add(abs(vwap), 0.01)))"
    )
    is_trap, err = check_add_accumulation(expr)
    assert is_trap is False
    assert err is None


def test_two_signal_adds_and_one_denominator_guard_passes() -> None:
    """2 signal additions + 1 denominator guard = 3 total 'add' operators.

    Accumulative count is 2 (< 3 limit) -> must PASS.
    """
    expr = "add(add(close, open), divide(high, add(abs(low), 0.001)))"
    is_trap, err = check_add_accumulation(expr)
    assert is_trap is False
    assert err is None


def test_strict_preflight_validator_integrates_offset_guard() -> None:
    """StrictAstPreflightValidator does not reject safe denominator add offset guards."""
    validator = StrictAstPreflightValidator()
    expr = (
        "add(divide(close, add(abs(volume), 1)), divide(returns, add(abs(vwap), 0.01)))"
    )
    valid, errors = validator.validate_expression(expr)
    assert valid is True
    assert errors == []
