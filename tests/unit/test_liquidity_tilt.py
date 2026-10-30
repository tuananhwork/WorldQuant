"""Liquidity tilt repairs LOW_SUB_UNIVERSE_SHARPE on strong alphas (ADR-219 amendment).

Evidence: 13 alphas at Sharpe 1.3-2.0 failed only LOW_SUB_UNIVERSE_SHARPE; LLM refinement
and optimizer children kept Sharpe but never cleared the check. Live: re-weighting toward
liquid names moved sub-universe Sharpe 0.72 -> 0.82 (limit 0.83) with rank(cap) and to 0.90
(limit 0.74, all IS checks passing) with power(rank(cap), 2).
"""

from __future__ import annotations

from unittest.mock import MagicMock

from brain_research.application.optimizer import AlphaOptimizerEngine
from brain_research.domain.alpha import default_catalog
from brain_research.domain.ast.liquidity_tilt import (
    LIQUIDITY_TILT_CHECK,
    liquidity_tilt_variants,
)
from brain_research.domain.ast.parser import parse_fast_expr

BASE = "group_neutralize(rank(ts_mean(returns, 20)), subindustry)"


def _call(node: object) -> tuple[str, list[object]]:
    name = str(getattr(node, "value", "") or getattr(node, "name", "")).lower()
    return name, list(
        getattr(node, "children", None) or getattr(node, "args", None) or []
    )


def _tilt_field(variant: str) -> str:
    """Field the variant tilts by; asserts the variant is multiply(BASE, <tilt>)."""
    name, args = _call(parse_fast_expr(variant))
    assert name == "multiply" and len(args) == 2
    assert args[0].to_expr().replace(" ", "") == BASE.replace(" ", "")  # type: ignore[attr-defined]
    return _fields(args[1])[0]


def _fields(node: object) -> list[str]:
    if getattr(node, "kind", "") == "field":
        return [str(getattr(node, "value", "") or getattr(node, "name", ""))]
    return [f for child in _call(node)[1] for f in _fields(child)]


def test_tilts_keep_the_signal_and_weight_it_by_a_liquidity_field() -> None:
    variants = liquidity_tilt_variants(BASE, {"cap", "adv20"})

    assert len(variants) == 3
    assert {_tilt_field(v) for v in variants} == {"cap", "adv20"}


def test_tilts_only_use_fields_the_catalog_has() -> None:
    assert {_tilt_field(v) for v in liquidity_tilt_variants(BASE, {"adv20"})} == {
        "adv20"
    }
    assert liquidity_tilt_variants(BASE, set()) == []


def _engine() -> AlphaOptimizerEngine:
    modeler = MagicMock()
    modeler.refine_candidate_with_llm.return_value = []
    return AlphaOptimizerEngine(catalog=default_catalog(), modeler=modeler)


def test_optimizer_tries_tilts_first_when_the_sub_universe_check_fails() -> None:
    variants = _engine().generate_optimization_variants(
        BASE, failing_checks=[LIQUIDITY_TILT_CHECK], max_variants=4
    )

    assert {_tilt_field(v) for v in variants[:3]} == {"cap", "adv20"}


def test_optimizer_does_not_tilt_when_the_check_passes() -> None:
    variants = _engine().generate_optimization_variants(
        BASE, failing_checks=["LOW_SHARPE"], max_variants=4
    )

    assert not any(v.replace(" ", "").startswith("multiply(") for v in variants)
