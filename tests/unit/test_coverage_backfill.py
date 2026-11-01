"""A single-date coverage gap behind CONCENTRATED_WEIGHT is repaired by backfilling the signal.

Of 75 dated CONCENTRATED_WEIGHT failures on strong simulations, 64 fell on the same day
(2022-01-25): few names had data, so the few that did carried the book. Truncation cannot cap
that. Live: ts_backfill(expr, 5) cleared the check for two blocked families (Sharpe 1.97 ->
1.90 with every IS check passing; 1.61 -> 1.56 with only the sub-universe check left).
"""

from __future__ import annotations

from unittest.mock import MagicMock

from brain_research.application.optimizer import AlphaOptimizerEngine
from brain_research.domain.alpha import default_catalog
from brain_research.domain.ast.coverage_backfill import (
    COVERAGE_GAP_CHECK,
    coverage_backfill,
)
from brain_research.domain.ast.liquidity_tilt import LIQUIDITY_TILT_CHECK
from brain_research.domain.ast.parser import parse_fast_expr

BASE = "group_neutralize(rank(ts_mean(returns, 20)), subindustry)"


def _norm(expr: str) -> str:
    return expr.replace(" ", "")


def _outer(expr: str) -> tuple[str, str]:
    node = parse_fast_expr(expr)
    name = str(getattr(node, "value", "") or getattr(node, "name", "")).lower()
    args = list(getattr(node, "children", None) or getattr(node, "args", None) or [])
    return name, args[0].to_expr() if args else ""


def test_backfill_wraps_the_whole_signal() -> None:
    name, inner = _outer(coverage_backfill(BASE))

    assert name == "ts_backfill"
    assert _norm(inner) == _norm(BASE)


def test_an_already_backfilled_signal_is_left_alone() -> None:
    once = coverage_backfill(BASE)

    assert coverage_backfill(once) == once


def _variants(checks: list[str]) -> list[str]:
    modeler = MagicMock()
    modeler.refine_candidate_with_llm.return_value = []
    engine = AlphaOptimizerEngine(catalog=default_catalog(), modeler=modeler)
    return engine.generate_optimization_variants(
        BASE, failing_checks=checks, max_variants=4
    )


def test_a_concentration_failure_tries_the_backfilled_signal_first() -> None:
    variants = _variants([COVERAGE_GAP_CHECK])

    assert _outer(variants[0])[0] == "ts_backfill"


def test_both_failures_tilt_the_backfilled_signal() -> None:
    variants = _variants([COVERAGE_GAP_CHECK, LIQUIDITY_TILT_CHECK])

    assert _outer(variants[0])[0] == "ts_backfill"
    tilted = [v for v in variants[1:3]]
    assert tilted and all(_outer(v)[0] == "multiply" for v in tilted)
    assert all(_norm(coverage_backfill(BASE)) in _norm(v) for v in tilted)


def test_no_concentration_failure_means_no_backfill() -> None:
    variants = _variants(["LOW_SHARPE"])

    assert not any(_outer(v)[0] == "ts_backfill" for v in variants)
