from brain_research.application.ast_validator import (
    StrictAstPreflightValidator,
    check_homogeneous_quantile_alignment,
)
from brain_research.domain.alpha import default_catalog


def test_check_homogeneous_quantile_alignment():
    """Verify check_homogeneous_quantile_alignment rejects heterogeneous rank/raw arithmetic combinations (ADR-168)."""
    # 1. Heterogeneous combinations (MUST FAIL)
    # Trace d62cfa6c failure motif: rank derivative minus raw product of returns & volatility
    bad_expr_1 = "subtract(analyst_revision_rank_derivative, multiply(ts_sum(returns, 3), ts_zscore(volume, 10)))"
    has_err_1, msg_1 = check_homogeneous_quantile_alignment(bad_expr_1)
    assert has_err_1 is True
    assert "HETEROGENEOUS_QUANTILE_ALIGNMENT" in (msg_1 or "")

    # Subtracting raw returns directly from a ranked close
    bad_expr_2 = "subtract(rank(close), returns)"
    has_err_2, msg_2 = check_homogeneous_quantile_alignment(bad_expr_2)
    assert has_err_2 is True
    assert "HETEROGENEOUS_QUANTILE_ALIGNMENT" in (msg_2 or "")

    # Adding a raw volume to a group_rank
    bad_expr_3 = "add(group_rank(sales, industry), volume)"
    has_err_3, msg_3 = check_homogeneous_quantile_alignment(bad_expr_3)
    assert has_err_3 is True
    assert "HETEROGENEOUS_QUANTILE_ALIGNMENT" in (msg_3 or "")

    # 2. Homogeneous and valid arithmetic combinations (MUST PASS)
    # Homogeneous group_rank difference (Sim #8 success motif: PnL +$2.39M, Sharpe 0.80)
    good_expr_1 = (
        "group_neutralize("
        "subtract(group_rank(ts_delta(sales, 30), industry), group_rank(ts_sum(returns, 5), industry)), "
        "industry)"
    )
    has_err_g1, msg_g1 = check_homogeneous_quantile_alignment(good_expr_1)
    assert has_err_g1 is False
    assert msg_g1 is None

    # Scalar offset from ts_rank (e.g. 1 - ts_rank(...))
    good_expr_2 = "subtract(1, ts_rank(volume, 20))"
    has_err_g2, msg_g2 = check_homogeneous_quantile_alignment(good_expr_2)
    assert has_err_g2 is False
    assert msg_g2 is None

    # Continuous raw difference (e.g. rel_ret_comp - returns, or close - open)
    good_expr_3 = "subtract(rel_ret_comp, returns)"
    has_err_g3, msg_g3 = check_homogeneous_quantile_alignment(good_expr_3)
    assert has_err_g3 is False
    assert msg_g3 is None

    # Homogeneous cross-sectional rank subtraction
    good_expr_4 = "group_neutralize(subtract(rank(analyst_revision_rank_derivative), rank(ts_decay_linear(skew, 10))), subindustry)"
    has_err_g4, msg_g4 = check_homogeneous_quantile_alignment(good_expr_4)
    assert has_err_g4 is False
    assert msg_g4 is None


def test_strict_ast_preflight_validator_enforces_quantile_alignment():
    """Verify StrictAstPreflightValidator rejects heterogeneous quantile mismatch via preflight interface."""
    validator = StrictAstPreflightValidator(default_catalog())
    bad_expr = "subtract(analyst_revision_rank_derivative, multiply(ts_sum(returns, 3), ts_zscore(volume, 10)))"
    is_valid, errors = validator.validate_expression(bad_expr)
    assert is_valid is False
    assert any("HETEROGENEOUS_QUANTILE_ALIGNMENT" in err for err in errors)
