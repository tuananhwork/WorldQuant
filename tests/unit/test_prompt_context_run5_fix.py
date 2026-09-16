"""Unit tests for Run 5 prompt context ingestion, directive preservation, return smoothing, and double-wrapping prevention."""

from datetime import datetime, timezone
from unittest.mock import MagicMock

from brain_research.application.generation import (
    AlphaGenerator,
    synthesize_remediation_directives,
)
from brain_research.domain.alpha import default_catalog
from brain_research.domain.models import ResearchClaim, ResearchPacket
from brain_research.domain.transformations import (
    remove_duplicate_outer_neutralization,
    transform_high_pnl_expression,
)


def _make_packet(hypothesis: str = "Return smoothing and turnover control") -> ResearchPacket:
    return ResearchPacket(
        packet_id="pkt-run5-test",
        source_manifest=["src-manifest-run5"],
        claims=[
            ResearchClaim(
                claim_id="claim-run5-1",
                text="Time-series decay smoothing of raw returns reduces high turnover while maintaining signal momentum.",
                source_ids=["src-run5-1"],
                as_of=datetime.now(timezone.utc),
                leakage_checked=True,
            )
        ],
        hypothesis=hypothesis,
        mechanism="Return factor smoothing and cross-sectional neutralization.",
        created_at=datetime.now(timezone.utc),
    )


def test_synthesize_remediation_directives_preserves_technical_directives() -> None:
    """Ensure synthesize_remediation_directives preserves specific technical guidance from AnalyzeNode/reflection_directives."""
    raw_directives = [
        "Incorporate temporal smoothing or regime-change hysteresis to suppress rapid signal flipping and cut turnover.",
        "Enforce sector level and position-level weight bounds to resolve portfolio concentration issues.",
        "HIGH_TURNOVER",
    ]

    clean = synthesize_remediation_directives(raw_directives)

    assert "Incorporate temporal smoothing or regime-change hysteresis to suppress rapid signal flipping and cut turnover." in clean
    assert "Enforce sector level and position-level weight bounds to resolve portfolio concentration issues." in clean
    # Check that generic boilerplate did not overwrite the specific directives
    assert not any("policy-relevant trade-off" in d for d in clean if "Incorporate temporal smoothing" in d)


def test_user_prompt_contains_return_smoothing_directive() -> None:
    """Ensure generator.generate() user_prompt includes Return Factor Smoothing & Turnover Control directive."""
    catalog = default_catalog()
    mock_client = MagicMock()
    mock_client.current_model_name = "mock-model"
    mock_client.complete_json.return_value = MagicMock(
        hypothesis="test hypothesis",
        expressions=["group_neutralize(group_rank(returns, subindustry), subindustry)"],
    )

    generator = AlphaGenerator(client=mock_client, catalog=catalog, max_candidates=2)
    packet = _make_packet("Test hypothesis for Run 5 return smoothing directive")

    generator.generate(packet=packet)

    assert mock_client.complete_json.called, "complete_json should have been called"
    call_args = mock_client.complete_json.call_args
    user_prompt = call_args.kwargs.get("user", "")

    return_smoothing_directive = (
        "Return Factor Smoothing & Turnover Control: Raw daily return factors (such as returns or zscore(returns)) cause HIGH_TURNOVER violations (> 0.70). Smooth return inputs with time-series transformations like ts_rank(returns, lookback) or ts_decay_linear(returns, lookback) to control daily noise while preserving signal momentum."
    )

    assert return_smoothing_directive in user_prompt, "user_prompt must contain Return Factor Smoothing Directive"


def test_transform_high_pnl_expression_avoids_double_wrapping() -> None:
    """Ensure transform_high_pnl_expression does not produce double outer group_neutralize wrappers."""
    catalog = default_catalog()
    already_wrapped = "group_neutralize(group_rank(multiply(returns, volume), subindustry), subindustry)"

    transformed = transform_high_pnl_expression(
        already_wrapped, window=5, group="subindustry", catalog=catalog
    )

    # Must NOT have nested group_neutralize inside group_neutralize
    assert "group_neutralize(group_rank(group_neutralize" not in transformed
    assert "group_neutralize(group_neutralize" not in transformed
    # Count occurrences of group_neutralize
    assert transformed.count("group_neutralize") == 1, f"Expected 1 group_neutralize in transformed expression, got {transformed.count('group_neutralize')}: {transformed}"


def test_transform_high_pnl_expression_smooths_raw_returns() -> None:
    """Ensure transform_high_pnl_expression replaces raw returns or zscore(returns) with temporal smoothing."""
    catalog = default_catalog()
    raw_expr = "group_neutralize(group_rank(multiply(returns, volume), subindustry), subindustry)"

    transformed = transform_high_pnl_expression(
        raw_expr, window=5, group="subindustry", catalog=catalog, smooth_op="ts_decay_linear"
    )

    # Returns must be smoothed
    assert "ts_decay_linear(returns" in transformed or "ts_rank(returns" in transformed
    # Factors in multiply must be group_rank wrapped
    assert "group_rank(" in transformed


def test_remove_duplicate_outer_neutralization() -> None:
    """Ensure remove_duplicate_outer_neutralization strips double outer neutralization layer."""
    catalog = default_catalog()
    double_wrapped = "group_neutralize(group_rank(group_neutralize(returns, subindustry), subindustry), subindustry)"

    cleaned = remove_duplicate_outer_neutralization(double_wrapped, catalog=catalog)

    assert cleaned.count("group_neutralize") == 1
