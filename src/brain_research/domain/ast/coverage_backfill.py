"""Coverage-gap backfill of a FASTEXPR signal (ADR-219 amendment, 2026-11-01).

CONCENTRATED_WEIGHT on strong alphas was mostly a single-date event: 64 of 75 dated failures
fell on 2022-01-25, when few names had data and the few that did carried the book, so
truncation could not cap it. Carrying each name's last value across short gaps restores the
cross-section on such days and leaves every other day unchanged. Live, wrapping the signal in
ts_backfill(expr, 5) cleared the check for two blocked families at a 3-5% Sharpe cost. Like
polarity inversion and the liquidity tilt, this is a check-targeted deterministic transform.
"""

from __future__ import annotations

from brain_research.domain.ast.parser import parse_fast_expr

__all__ = ["COVERAGE_GAP_CHECK", "coverage_backfill"]

COVERAGE_GAP_CHECK = "CONCENTRATED_WEIGHT"
_WINDOW = 5


def coverage_backfill(expression: str) -> str:
    """Return ``ts_backfill(expr, 5)``, or ``expr`` when it is already backfilled outermost."""
    node = parse_fast_expr(expression)
    if str(node.value or node.name or "").lower() == "ts_backfill":
        return expression
    return f"ts_backfill({expression.strip()}, {_WINDOW})"
