"""Unit tests for Signal Taxonomy & Auto-Mutator script."""

import json
from pathlib import Path

from scripts.signal_mutator import (
    AutoMutator,
    SignalFamilyCode,
    SignalTaxonomy,
)
from scripts.signal_mutator import (
    main as mutator_main,
)


def test_signal_taxonomy_families() -> None:
    families = SignalTaxonomy.get_families()
    assert len(families) == 3
    family_codes = {f.code for f in families}
    assert family_codes == {
        SignalFamilyCode.VOLUME_MICROSTRUCTURE,
        SignalFamilyCode.VOLATILITY_PRICE_RANGE,
        SignalFamilyCode.FINANCIAL_HEALTH_EARNINGS_QUALITY,
    }


def test_signal_taxonomy_classification() -> None:
    vol_expr = "volume / ts_mean(volume, 20)"
    cls_vol = SignalTaxonomy.classify_expression(vol_expr)
    assert cls_vol["primary_family"] == SignalFamilyCode.VOLUME_MICROSTRUCTURE.value

    range_expr = "(close - low) / (high - low + 0.001)"
    cls_range = SignalTaxonomy.classify_expression(range_expr)
    assert cls_range["primary_family"] == SignalFamilyCode.VOLATILITY_PRICE_RANGE.value

    fin_expr = "cashflow_op / net_income"
    cls_fin = SignalTaxonomy.classify_expression(fin_expr)
    assert cls_fin["primary_family"] == SignalFamilyCode.FINANCIAL_HEALTH_EARNINGS_QUALITY.value

    hybrid_expr = "rank(volume / ts_mean(volume, 20)) * rank(net_income)"
    cls_hybrid = SignalTaxonomy.classify_expression(hybrid_expr)
    assert cls_hybrid["is_hybrid"] is True
    assert cls_hybrid["has_fundamental"] is True


def test_auto_mutator_generate_pool() -> None:
    mutator = AutoMutator(seed=42)
    pool = mutator.generate_candidate_pool(count=10)

    assert len(pool) == 10
    families_in_pool = {cand.family_code for cand in pool}
    assert len(families_in_pool) == 3

    for cand in pool:
        assert cand.candidate_id.startswith("ALPHA_TAX_")
        assert cand.name != ""
        assert cand.expression != ""
        assert cand.hypothesis != ""
        assert cand.fundamental_factor != ""
        assert cand.mutation_rule != ""
        assert len(cand.tags) > 0


def test_auto_mutator_main_execution(tmp_path: Path, monkeypatch) -> None:
    out_file = tmp_path / "test_pool.json"
    monkeypatch.setattr("sys.argv", ["signal_mutator.py", "--count", "10", "--seed", "42", "--output", str(out_file)])

    mutator_main()

    assert out_file.exists()
    with open(out_file, encoding="utf-8") as f:
        data = json.load(f)

    assert data["pool_size"] == 10
    assert len(data["candidates"]) == 10
