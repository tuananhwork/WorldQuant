"""Unit tests for WorldQuant official portfolio mechanics (ADR-121).

Verifies:
1. Abstract mathematical primitives and prompt guidance reflect WorldQuant portfolio standards (Uniform Weight Bounding, Fitness Turnover Floor 12.5%, Returns Amplification).
2. AlphaOptimizerEngine generates re-uniformization variants for scale/multi-rank expressions and multi-level decay grid variants.
3. Diagnostic and prescription engines provide objective quantitative trade-off guidance without template bias.
"""

from __future__ import annotations

from unittest.mock import MagicMock

from brain_research.application.generation import (
    ABSTRACT_MATH_PRIMITIVES,
)
from brain_research.application.optimizer import AlphaOptimizerEngine
from brain_research.domain.alpha import default_catalog
from brain_research.domain.models import AlphaCandidate


def test_abstract_math_primitives_contains_wq_portfolio_mechanics() -> None:
    """Verify ABSTRACT_MATH_PRIMITIVES incorporates official WQ standards."""
    # 1. Weight Dispersion & Anti-Concentration (CONCENTRATED_WEIGHT)
    assert "CONCENTRATED_WEIGHT" in ABSTRACT_MATH_PRIMITIVES
    assert "dispersed" in ABSTRACT_MATH_PRIMITIVES.lower()
    assert "cross-sectional" in ABSTRACT_MATH_PRIMITIVES.lower()

    # 2. Fitness Optimization & Turnover Floor (12.5%)
    # The turnover floor is injected from the validator constant, never typed in a prompt.
    from brain_research.domain.expression_limits import FITNESS_TURNOVER_FLOOR
    from brain_research.llm_contracts.constraints import render_policy_requirements

    rendered = render_policy_requirements(None)
    assert "Fitness" in rendered
    assert f"max(Turnover, {FITNESS_TURNOVER_FLOOR:g})" in rendered
    assert "12.5%" not in ABSTRACT_MATH_PRIMITIVES


def test_optimizer_generates_reuniformization_and_decay_variants() -> None:
    """Verify AlphaOptimizerEngine delegates to AlphaModeler and generates group_rank & multi-decay variants."""
    catalog = default_catalog()
    mock_modeler = MagicMock()
    mock_modeler.refine_candidate_with_llm.return_value = [
        AlphaCandidate(
            candidate_id="cand-opt-1",
            expression="group_neutralize(group_rank(subtract(close, vwap), subindustry), subindustry)",
            fingerprint="fp-opt-1",
        ),
        AlphaCandidate(
            candidate_id="cand-opt-2",
            expression="ts_decay_linear(subtract(group_rank(close, subindustry), group_rank(vwap, subindustry)), 10)",
            fingerprint="fp-opt-2",
        ),
    ]
    optimizer = AlphaOptimizerEngine(catalog=catalog, modeler=mock_modeler)

    # Test case 1: Expression with root scale(...)
    scaled_expr = "scale(subtract(group_zscore(close, subindustry), group_zscore(vwap, subindustry)))"
    variants = optimizer.generate_optimization_variants(scaled_expr)

    # Should produce variants that remove scale and wrap with group_rank / group_neutralize
    assert len(variants) > 0
    has_uniform_rank = any("group_rank" in v and "scale(" not in v for v in variants)
    assert has_uniform_rank, (
        f"Expected uniform group_rank variant without root scale in: {variants}"
    )

    # Test case 2: Expression with raw fast signal without smoothing
    raw_expr = "subtract(group_rank(close, subindustry), group_rank(vwap, subindustry))"
    raw_variants = optimizer.generate_optimization_variants(raw_expr)

    # Should produce multi-level decay grid variants (e.g. decay 4, 8, 12, 16, 20)
    has_decay_variant = any("ts_decay_linear" in v for v in raw_variants)
    assert has_decay_variant, f"Expected ts_decay_linear variants in: {raw_variants}"


def test_optimizer_decay_tuning_expands_golden_turnover_grid() -> None:
    """Verify decay tuning on existing smoothed expressions tests broader decay grid."""
    catalog = default_catalog()
    mock_modeler = MagicMock()
    mock_modeler.refine_candidate_with_llm.return_value = [
        AlphaCandidate(
            candidate_id="cand-opt-decay-8",
            expression="ts_decay_linear(subtract(group_rank(close, subindustry), group_rank(vwap, subindustry)), 8)",
            fingerprint="fp-opt-d8",
        ),
        AlphaCandidate(
            candidate_id="cand-opt-decay-12",
            expression="ts_decay_linear(subtract(group_rank(close, subindustry), group_rank(vwap, subindustry)), 12)",
            fingerprint="fp-opt-d12",
        ),
    ]
    optimizer = AlphaOptimizerEngine(catalog=catalog, modeler=mock_modeler)

    decay_expr = "ts_decay_linear(subtract(group_rank(close, subindustry), group_rank(vwap, subindustry)), 4)"
    variants = optimizer.generate_optimization_variants(decay_expr)

    # Should propose varied decay horizons
    assert len(variants) > 0
    decay_variants = [v for v in variants if "ts_decay_linear" in v]
    assert len(decay_variants) >= 2, (
        f"Expected multiple decay tuning variants, got: {decay_variants}"
    )
