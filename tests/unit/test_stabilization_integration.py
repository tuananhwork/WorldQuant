"""Unit test verifying SubUniverseStabilizer and remediation candidate generation."""

from brain_research.domain.alpha import default_catalog
from brain_research.domain.transformations import SubUniverseStabilizer


def test_sub_universe_stabilizer_methods():
    catalog = default_catalog()
    stabilizer = SubUniverseStabilizer(catalog=catalog)
    expr = "add(ts_zscore(returns, 20), ts_zscore(volume, 20))"

    # Test apply_group_neutralization
    gn_variant = stabilizer.apply_group_neutralization(expr, "subindustry")
    assert gn_variant is not None
    val_gn = stabilizer.compiler.validate(gn_variant)
    assert val_gn.valid

    # Test apply_liquidity_weighting
    lw_variant = stabilizer.apply_liquidity_weighting(expr, "volume")
    assert lw_variant is not None
    val_lw = stabilizer.compiler.validate(lw_variant)
    assert val_lw.valid

    # Test generate_stabilized_variants with explicit candidates
    explicit = [f"group_neutralize(group_rank({expr}, subindustry), subindustry)"]
    variants = stabilizer.generate_stabilized_variants(
        expr, explicit_candidates=explicit
    )
    assert len(variants) > 0
    for v in variants:
        val = stabilizer.compiler.validate(v)
        assert val.valid
