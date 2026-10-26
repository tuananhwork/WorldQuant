"""Tests for AST depth pruning and automatic quantile alignment (ADR-204)."""

from brain_research.domain.alpha import ExpressionCompiler, default_catalog
from brain_research.domain.ast.stabilizers_prune import auto_prune_ast_depth
from brain_research.domain.ast.stabilizers_quantiles import (
    auto_align_heterogeneous_quantiles,
)


def test_auto_prune_ast_depth_flattens_excessive_nesting() -> None:
    """Verify that auto_prune_ast_depth simplifies redundant wrappers when AST depth exceeds 10,

    allowing the expression to pass compiler validation without LLM syntax repair calls.
    """
    catalog = default_catalog()
    compiler = ExpressionCompiler(catalog)

    # An expression with depth 11 (exceeds limit 10) due to redundant outer decay and neutralization wrappers
    nested_expr = (
        "group_neutralize("
        "ts_decay_linear("
        "subtract("
        "group_rank(ts_decay_linear(divide(ts_delta(ts_backfill(ts_zscore(ts_mean(ts_decay_linear(returns, 5), 5), 20), 60), 10), add(abs(close), 0.001)), 10), subindustry), "
        "group_rank(close, subindustry)), "
        "5), "
        "subindustry)"
    )

    # Initial validation should fail due to depth > 10
    val_initial = compiler.validate(nested_expr)
    assert not val_initial.valid
    assert any("exceeds limit 10" in str(err) for err in val_initial.errors)

    # After auto_prune_ast_depth, the expression must have depth <= 9 and pass compiler validation
    pruned_expr = auto_prune_ast_depth(nested_expr, max_depth=9)
    val_pruned = compiler.validate(pruned_expr)
    assert val_pruned.valid, f"Pruned expression failed validation: {val_pruned.errors}"


def test_auto_align_heterogeneous_quantiles_resolves_mismatch() -> None:
    """Verify that auto_align_heterogeneous_quantiles wraps unranked continuous variables

    in quantile rank space when combined with rank terms via subtract/add.
    """
    from brain_research.application.ast_validator import (
        check_homogeneous_quantile_alignment,
    )

    # Expression combining group_rank with unranked continuous close
    mismatched_expr = "group_neutralize(subtract(group_rank(anl4_afv4_eps_mean, subindustry), close), subindustry)"

    has_error, err_msg = check_homogeneous_quantile_alignment(mismatched_expr)
    assert has_error
    assert "HETEROGENEOUS_QUANTILE_ALIGNMENT" in (err_msg or "")

    # Auto align
    aligned_expr = auto_align_heterogeneous_quantiles(mismatched_expr)
    has_error_after, _ = check_homogeneous_quantile_alignment(aligned_expr)
    assert not has_error_after, f"Aligned expression still has error: {aligned_expr}"
