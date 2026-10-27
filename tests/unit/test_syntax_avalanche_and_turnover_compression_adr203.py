"""TDD Unit Tests for ADR-203:
Prevent Group Operator Nesting Avalanche, Align Fundamental Delays, and Compress Turnover for Target Fitness.
"""

from brain_research.application.ast_validator import check_group_operator_nesting
from brain_research.domain.ast.ast_metric_space import compute_group_operator_depth
from brain_research.domain.ast.stabilizers import auto_flatten_nested_group_ranks
from brain_research.llm_contracts.refinement.prompts import REFINEMENT_SYSTEM_PROMPT


def test_auto_flatten_nested_group_ranks_reduces_depth_to_allowed() -> None:
    """Verify auto_flatten_nested_group_ranks deterministically flattens expressions with group depth > 2."""
    expr_depth_3 = (
        "group_neutralize("
        "subtract(0, ts_decay_linear("
        "group_rank(multiply("
        "group_rank(ts_delta(close, 60), subindustry), "
        "group_rank(ts_zscore(ts_delta(implied_volatility_mean_skew_20, 10), 60), subindustry)"
        "), subindustry), 9)), subindustry)"
    )

    assert compute_group_operator_depth(expr_depth_3) > 2
    is_invalid, err = check_group_operator_nesting(expr_depth_3, max_depth=2)
    assert is_invalid is True
    assert "EXCESSIVE_GROUP_OPERATOR_NESTING" in err

    flattened = auto_flatten_nested_group_ranks(expr_depth_3, max_depth=2)
    assert compute_group_operator_depth(flattened) <= 2
    is_invalid_after, err_after = check_group_operator_nesting(flattened, max_depth=2)
    assert is_invalid_after is False
    assert err_after is None
    # Inner group_rank should be replaced by rank()
    assert "rank(ts_delta(close, 60))" in flattened


def test_refinement_system_prompt_includes_adr203_guardrails() -> None:
    """Verify REFINEMENT_SYSTEM_PROMPT includes debiased group nesting limit, cadence alignment, and turnover trade-off guidance (ADR-212)."""
    from brain_research.domain.expression_limits import MAX_GROUP_OPERATOR_NESTING

    assert (
        f"nested at most {MAX_GROUP_OPERATOR_NESTING} levels deep"
        in REFINEMENT_SYSTEM_PROMPT
    )
    assert "turnover" in REFINEMENT_SYSTEM_PROMPT.lower()
    assert "cadence" in REFINEMENT_SYSTEM_PROMPT.lower()
