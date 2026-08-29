"""Unit tests for AST Structural Distance and Weisfeiler-Lehman tree novelty."""

from __future__ import annotations

from brain_research.domain.models import AlphaCandidate
from brain_research.domain.portfolio import (
    ASTDistanceCalculator,
    FactorVectorExtractor,
    LocalPortfolioNoveltyHook,
)


def test_ast_distance_commutative_invariance() -> None:
    """A + B and B + A produce identical canonical representations and distance 0."""
    expr1 = "close + open"
    expr2 = "open + close"
    sim = ASTDistanceCalculator.compute_similarity(expr1, expr2)
    dist = ASTDistanceCalculator.compute_distance(expr1, expr2)
    assert sim == 1.0
    assert dist == 0.0

    # Multiplication commutativity
    expr3 = "rank(close * volume)"
    expr4 = "rank(volume * close)"
    sim_mul = ASTDistanceCalculator.compute_similarity(expr3, expr4)
    assert sim_mul == 1.0


def test_ast_distance_structural_difference() -> None:
    """Structurally disparate expressions have high AST distance."""
    expr1 = "rank(close)"
    expr2 = "ts_decay_linear(group_rank(pe, subindustry), 10)"
    dist = ASTDistanceCalculator.compute_distance(expr1, expr2)
    assert dist > 0.60


def test_ast_distance_parameter_sensitivity() -> None:
    """Expressions differing only in parameter windows with abstraction enabled."""
    expr1 = "ts_decay_linear(rank(close), 5)"
    expr2 = "ts_decay_linear(rank(close), 10)"
    # Default constant abstraction (numbers -> CONST) yields 0.0 distance
    sim = ASTDistanceCalculator.compute_similarity(expr1, expr2)
    dist = ASTDistanceCalculator.compute_distance(expr1, expr2)
    assert sim == 1.0
    assert dist == 0.0

    # Disabling constant abstraction produces non-zero distance
    sim_exact = ASTDistanceCalculator.compute_similarity(
        expr1, expr2, abstract_constants=False
    )
    dist_exact = ASTDistanceCalculator.compute_distance(
        expr1, expr2, abstract_constants=False
    )
    assert 0.40 <= sim_exact <= 0.95
    assert 0.05 <= dist_exact <= 0.60


def test_ast_distance_constant_abstraction_parameter_jittering() -> None:
    """Parameter jittering (20 vs 21) is caught as 0.0 structural distance."""
    expr1 = "rank(ts_mean(close, 20))"
    expr2 = "rank(ts_mean(close, 21))"

    dist_abstract = ASTDistanceCalculator.compute_distance(expr1, expr2)
    assert dist_abstract == 0.0  # Identical template structure

    dist_exact = ASTDistanceCalculator.compute_distance(
        expr1, expr2, abstract_constants=False
    )
    assert dist_exact > 0.0


def test_semantic_factor_vector_extractor() -> None:
    """FactorVectorExtractor categorizes price vs fundamental vs sentiment fields."""
    price_expr = "ts_decay_linear(rank(close - open), 5)"
    fund_expr = "group_neutralize(group_rank(pe, subindustry), sector)"
    sent_expr = "ts_delta(target_price, 5)"

    vec_price = FactorVectorExtractor.extract_vector(price_expr)
    vec_fund = FactorVectorExtractor.extract_vector(fund_expr)
    vec_sent = FactorVectorExtractor.extract_vector(sent_expr)

    assert vec_price["price"] > 0.0
    assert vec_fund["valuation"] > 0.0
    assert vec_sent["sentiment"] > 0.0

    sim = FactorVectorExtractor.compute_cosine_similarity(vec_price, vec_fund)
    assert sim < 0.60


def test_local_portfolio_novelty_hook_rejects_duplicate_or_near_identical() -> None:
    """Detects high structural similarity against reference portfolio."""
    hook = LocalPortfolioNoveltyHook()
    portfolio = [
        "ts_decay_linear(rank(close), 5)",
        "group_rank(pe, subindustry)",
    ]

    # Exact duplicate
    cand_dup = AlphaCandidate(
        candidate_id="c1",
        expression="ts_decay_linear(rank(close), 5)",
        fingerprint="fp1",
    )
    res_dup = hook.check_novelty(cand_dup, portfolio)
    assert res_dup.is_novel is False
    assert res_dup.structural_novelty_score == 0.0

    # Completely novel alpha in sentiment / order flow
    cand_novel = AlphaCandidate(
        candidate_id="c2",
        expression="multiply(rank(target_price), rank(eps_est_revisions))",
        fingerprint="fp2",
    )
    res_novel = hook.check_novelty(cand_novel, portfolio)
    assert res_novel.is_novel is True
    assert res_novel.structural_novelty_score > 0.60


def test_effective_independent_count_pca_trace() -> None:
    """N_eff evaluates to 1.0 for correlated expressions and ~3.0 for orthogonal."""
    from brain_research.domain.manager import (
        FactorCartography,
        FactorTheme,
        compute_effective_independent_count,
    )

    # 3 parameter variants of the exact same template
    correlated_exprs = [
        "rank(ts_mean(close, 10))",
        "rank(ts_mean(close, 20))",
        "rank(ts_mean(close, 30))",
    ]
    n_eff_corr = compute_effective_independent_count(correlated_exprs)
    assert n_eff_corr == 1.0  # 3 Alphas contribute 1.0 effective signal

    # 3 structurally orthogonal expressions
    orthogonal_exprs = [
        "rank(close - open)",
        "group_rank(pe, subindustry)",
        "ts_delta(target_price, 5)",
    ]
    n_eff_ortho = compute_effective_independent_count(orthogonal_exprs)
    assert n_eff_ortho > 2.0  # 3 Alphas contribute nearly 3.0 effective signals

    # Verify integration with FactorCartography
    cartography = FactorCartography()
    for expr in correlated_exprs:
        cartography.record_promoted_alpha(
            FactorTheme.PRICE_MOMENTUM_REVERSAL, expression=expr
        )

    assert cartography.get_portfolio_count(FactorTheme.PRICE_MOMENTUM_REVERSAL) == 3
    assert (
        cartography.get_effective_portfolio_count(FactorTheme.PRICE_MOMENTUM_REVERSAL)
        == 1.0
    )


def test_ast_distance_parse_fallback_regex() -> None:
    """Fallback tokenization properly abstracts numbers using fixed regex."""
    # Invalid syntax to force AST parse exception fallback
    expr1 = "123.45 + INVALID SYNTAX % ! 67"
    tokens = ASTDistanceCalculator._parse_and_canonicalize(
        expr1, abstract_constants=True
    )
    assert "CONST" in tokens
