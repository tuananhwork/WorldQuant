"""Unit tests for near-miss parameter grid variants."""

from brain_research.domain.alpha import ExpressionCompiler, default_catalog
from brain_research.domain.transformations import generate_near_miss_parameter_variants


def test_generate_near_miss_parameter_variants_decay_tuning() -> None:
    catalog = default_catalog()
    compiler = ExpressionCompiler(catalog)
    expr = "ts_decay_linear(group_neutralize(group_rank(subtract(group_rank(subtract(adv20, ts_mean(adv20, 20)), industry), group_rank(ts_decay_linear(returns, 3), industry)), subindustry), subindustry), 4)"

    variants = generate_near_miss_parameter_variants(
        expr,
        catalog=catalog,
        decays=(6, 8, 10, 15),
        groups=("subindustry", "industry"),
    )

    assert len(variants) > 0
    # Verify all variants are valid FASTEXPR
    for v in variants:
        val = compiler.validate(v)
        assert val.valid, f"Generated variant {v} is invalid: {val.errors}"
        # Ensure subtraction is preserved, not corrupted to division
        assert "subtract(" in v
        assert "divide(" not in v


def test_generate_near_miss_parameter_variants_unwrapped_core() -> None:
    catalog = default_catalog()
    compiler = ExpressionCompiler(catalog)
    expr = "subtract(group_rank(adv20, industry), group_rank(returns, industry))"

    variants = generate_near_miss_parameter_variants(
        expr,
        catalog=catalog,
        decays=(4, 8, 12),
        groups=("subindustry", "industry"),
    )

    assert len(variants) > 0
    for v in variants:
        val = compiler.validate(v)
        assert val.valid, f"Generated variant {v} is invalid: {val.errors}"
        assert "ts_decay_linear" in v
        assert "group_neutralize" in v
