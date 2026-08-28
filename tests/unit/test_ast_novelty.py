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
    """Expressions differing only in parameter windows have moderate distance."""
    expr1 = "ts_decay_linear(rank(close), 5)"
    expr2 = "ts_decay_linear(rank(close), 10)"
    sim = ASTDistanceCalculator.compute_similarity(expr1, expr2)
    dist = ASTDistanceCalculator.compute_distance(expr1, expr2)
    assert 0.40 <= sim <= 0.85
    assert 0.15 <= dist <= 0.60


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
