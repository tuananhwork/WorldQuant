"""Unit tests for Run 6 prompt debiasing, AST unwrapping, and Sharpe optimization fixes."""

from datetime import datetime, timezone
from unittest.mock import MagicMock

from brain_research.application.generation import AlphaGenerator
from brain_research.domain.alpha import ExpressionCompiler, default_catalog
from brain_research.domain.models import ResearchClaim, ResearchPacket
from brain_research.domain.transformations import (
    normalize_financial_ratio_expression,
    transform_high_pnl_expression,
)


def _make_packet(hypothesis: str = "Return smoothing and turnover control") -> ResearchPacket:
    return ResearchPacket(
        packet_id="pkt-run6-test",
        source_manifest=["src-manifest-run6"],
        claims=[
            ResearchClaim(
                claim_id="claim-run6-1",
                text="High-frequency price return inputs should be smoothed with rolling time-series operators.",
                source_ids=["src-run6-1"],
                as_of=datetime.now(timezone.utc),
                leakage_checked=True,
            )
        ],
        hypothesis=hypothesis,
        mechanism="Return factor smoothing and cross-sectional neutralization.",
        created_at=datetime.now(timezone.utc),
    )


def test_generation_prompt_purity_run6() -> None:
    """Verify that AlphaGenerator prompts do not contain hardcoded formula names like ts_rank(returns, 5) or zscore(returns)."""
    catalog = default_catalog()
    mock_client = MagicMock()
    mock_client.current_model_name = "mock-model"
    mock_client.complete_json.return_value = MagicMock(
        hypothesis="test hypothesis",
        expressions=["group_neutralize(group_rank(returns, subindustry), subindustry)"],
    )

    generator = AlphaGenerator(client=mock_client, catalog=catalog, max_candidates=2)
    packet = _make_packet("Test hypothesis for Run 6 prompt purity")

    generator.generate(packet=packet)

    assert mock_client.complete_json.called, "complete_json should have been called"
    call_args = mock_client.complete_json.call_args
    user_prompt = call_args.kwargs.get("user", "")
    system_prompt = call_args.kwargs.get("system", "")
    full_prompt_text = str(system_prompt) + "\n" + str(user_prompt)

    # Check that hardcoded formula patterns are absent
    assert "ts_rank(returns, 5)" not in full_prompt_text, "Prompt must not contain hardcoded ts_rank(returns, 5)"
    assert "zscore(returns)" not in full_prompt_text, "Prompt must not contain hardcoded zscore(returns)"
    assert "ts_decay_linear(returns, 5)" not in full_prompt_text, "Prompt must not contain hardcoded ts_decay_linear(returns, 5)"

    # Check that standardized English directive is present
    assert "Return Factor Smoothing & Turnover Control:" in full_prompt_text
    assert "High-frequency price return inputs should be smoothed with rolling time-series operators" in full_prompt_text


def test_normalize_financial_ratio_expression_unwraps_outer_groups() -> None:
    """Verify normalize_financial_ratio_expression unwraps outer groups and prevents double outer wrapping."""
    catalog = default_catalog()
    compiler = ExpressionCompiler(catalog)

    already_wrapped = (
        "ts_decay_linear(group_neutralize(group_rank("
        "subtract(anl4_fs_detail_estimates_basic_af_v4_nd_eps_number, snt_buzz_bfl), "
        "subindustry), subindustry), 4)"
    )

    normalized = normalize_financial_ratio_expression(already_wrapped, catalog=catalog, decay=8)
    val = compiler.validate(normalized)
    assert val.valid, f"Normalized expression must be valid: {normalized}"

    # Count occurrences of group_neutralize and ts_decay_linear
    gn_count = normalized.count("group_neutralize")
    decay_count = normalized.count("ts_decay_linear")

    assert gn_count <= 2, f"Expression should not have triple/quadruple group_neutralize wrappers: {normalized}"
    assert decay_count <= 1, f"Expression must not have nested ts_decay_linear wrappers: {normalized}"


def test_transform_high_pnl_expression_sharpe_optimization_decay_and_delta() -> None:
    """Verify transform_high_pnl_expression generates parameter-optimized and velocity-transformed candidates."""
    catalog = default_catalog()
    compiler = ExpressionCompiler(catalog)

    cand_8c73e0ef = (
        "ts_decay_linear(group_neutralize(group_rank(add("
        "group_rank(anl4_fs_detail_estimates_basic_af_v4_nd_eps_number, industry), "
        "group_rank(snt_buzz_bfl, industry)), subindustry), subindustry), 4)"
    )

    # Test window optimization (decay=8, 10, 15)
    for decay_win in (8, 10, 15):
        transformed = transform_high_pnl_expression(cand_8c73e0ef, window=decay_win, catalog=catalog)
        val = compiler.validate(transformed)
        assert val.valid, f"Transformed expression for window={decay_win} must be valid: {transformed}"
        assert f"{decay_win}" in transformed, f"Transformed expression must contain lookback window {decay_win}"

    # Test velocity ts_delta transformation
    delta_transformed = transform_high_pnl_expression(
        cand_8c73e0ef, window=10, catalog=catalog, use_delta=True, delta_window=5
    )
    val_delta = compiler.validate(delta_transformed)
    assert val_delta.valid, f"Delta-transformed expression must be valid: {delta_transformed}"
    assert "ts_delta" in delta_transformed, f"Expression must contain ts_delta: {delta_transformed}"
