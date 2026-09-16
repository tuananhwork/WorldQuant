"""Unit tests for Run 4 prompt context ingestion and multi-factor product rank normalization."""

from datetime import datetime, timezone
from unittest.mock import MagicMock

from brain_research.application.generation import AlphaGenerator
from brain_research.domain.alpha import default_catalog
from brain_research.domain.models import ResearchClaim, ResearchPacket
from brain_research.domain.transformations import transform_high_pnl_expression


def _make_packet(hypothesis: str = "Target price dispersion and velocity") -> ResearchPacket:
    return ResearchPacket(
        packet_id="pkt-run4-test",
        source_manifest=["src-manifest-run4"],
        claims=[
            ResearchClaim(
                claim_id="claim-run4-1",
                text="Disagreement and estimate dispersion predict target price velocity.",
                source_ids=["src-run4-1"],
                as_of=datetime.now(timezone.utc),
                leakage_checked=True,
            )
        ],
        hypothesis=hypothesis,
        mechanism="Multi-factor interaction dynamics.",
        created_at=datetime.now(timezone.utc),
    )


def test_generate_system_prompt_contains_run4_directives() -> None:
    """Ensure generator.generate() includes both directives in system_prompt sent to LLM."""
    catalog = default_catalog()
    mock_client = MagicMock()
    mock_client.current_model_name = "mock-model"
    mock_client.complete_json.return_value = MagicMock(
        hypothesis="test hypothesis",
        expressions=["group_neutralize(group_rank(operating_income, subindustry), subindustry)"],
    )

    generator = AlphaGenerator(client=mock_client, catalog=catalog, max_candidates=2)
    packet = _make_packet("Test hypothesis for Run 4 system prompt directives")

    generator.generate(packet=packet)

    assert mock_client.complete_json.called, "complete_json should have been called"
    call_args = mock_client.complete_json.call_args
    sys_prompt = call_args.kwargs.get("system", "")

    field_subset_directive = (
        "Field Subset Selection: When multiple candidate fields are available, "
        "construct each candidate expression using a focused, economically complementary "
        "subset of 2 to 3 fields rather than combining all available fields into a single "
        "multi-term expression. Compact 2 to 3 field interactions maximize signal-to-noise ratio and backtest Sharpe."
    )
    multi_factor_directive = (
        "Multi-Factor Product Normalization: When multiplying or combining interaction terms (e.g. multiply(A, B)), "
        "wrap each constituent factor in group_rank(factor, group) or cross-sectional rank prior to multiplication "
        "to ensure bounded factor distributions and prevent portfolio weight concentration (CONCENTRATED_WEIGHT)."
    )

    assert field_subset_directive in sys_prompt, "system_prompt must contain Field Subset Selection Directive"
    assert multi_factor_directive in sys_prompt, "system_prompt must contain Multi-Factor Product Normalization Directive"


def test_transform_high_pnl_expression_wraps_unranked_factors_in_multiply() -> None:
    """Ensure transform_high_pnl_expression automatically wraps un-ranked factor operands in group_rank."""
    catalog = default_catalog()
    raw_expr = "multiply(operating_income, assets)"

    transformed = transform_high_pnl_expression(raw_expr, window=5, group="subindustry", catalog=catalog)

    assert "multiply(group_rank(ts_decay_linear(operating_income,5),subindustry),group_rank(ts_decay_linear(assets,5),subindustry))" in transformed or \
           "multiply(group_rank(ts_decay_linear(operating_income, 5), subindustry), group_rank(ts_decay_linear(assets, 5), subindustry))" in transformed


def test_transform_high_pnl_expression_preserves_existing_group_rank() -> None:
    """Ensure transform_high_pnl_expression does not double-wrap operands that are already rank-wrapped."""
    catalog = default_catalog()
    raw_expr = "multiply(group_rank(operating_income, subindustry), assets)"

    transformed = transform_high_pnl_expression(raw_expr, window=5, group="subindustry", catalog=catalog)

    assert "group_rank(group_rank(" not in transformed
    assert "group_rank(operating_income,subindustry)" in transformed or "group_rank(operating_income, subindustry)" in transformed
