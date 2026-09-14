"""Unit tests for debiasing AlphaAgent.mutate_expression and turnover remediation."""

from brain_research.agents.alpha_agent import AlphaAgent
from brain_research.domain.alpha import (
    BrainCatalog,
    ExpressionCompiler,
    default_catalog,
)
from brain_research.domain.transformations import ASTGeneticEngine
from brain_research.graph.autonomous import build_evaluation_reflection_feedback


class DummyGenerator:
    """Minimal generator dummy for testing AlphaAgent."""

    def __init__(self, catalog: BrainCatalog | None = None) -> None:
        self.catalog = catalog or default_catalog()
        self.compiler = ExpressionCompiler(self.catalog)


def test_mutate_expression_does_not_wrap_with_fixed_template() -> None:
    """Ensure mutate_expression does not inject hardcoded group_neutralize(ts_decay_linear(...))."""
    catalog = default_catalog()
    agent = AlphaAgent(generator=DummyGenerator(catalog), catalog=catalog)  # type: ignore[arg-type]

    expr = "rank(close)"
    mutations_to = agent.mutate_expression(expr, rejection_reasons=["HIGH_TURNOVER"], limit=6)
    mutations_comb = agent.mutate_expression(
        expr, rejection_reasons=["HIGH_TURNOVER", "LOW_FITNESS"], limit=6
    )

    all_mutations = mutations_to + mutations_comb
    for mutated in all_mutations:
        # Must not contain hardcoded outer template wrapper:
        assert not mutated.startswith("group_neutralize(ts_decay_linear(")
        assert not mutated.startswith("group_neutralize(ts_decay_exp_window(")
        assert "group_neutralize(ts_decay_linear(" not in mutated


def test_mutate_expression_explicit_candidates_strict_validation() -> None:
    """Explicit candidates must be validated strictly against active catalog."""
    catalog = default_catalog()
    agent = AlphaAgent(generator=DummyGenerator(catalog), catalog=catalog)  # type: ignore[arg-type]

    expr = "rank(close)"
    valid_candidate = "ts_mean(close, 10)"
    invalid_candidate = "invalid_op(close, 10)"

    mutated = agent.mutate_expression(
        expr,
        rejection_reasons=["HIGH_TURNOVER"],
        explicit_candidates=[valid_candidate, invalid_candidate],
    )
    assert "ts_mean(close,10)" in mutated or "ts_mean(close, 10)" in mutated
    assert not any("invalid_op" in m for m in mutated)


def test_mutate_expression_self_correlation_decorrelation() -> None:
    """Self correlation failure triggers AST decorrelation without template wrapping."""
    catalog = default_catalog()
    agent = AlphaAgent(generator=DummyGenerator(catalog), catalog=catalog)  # type: ignore[arg-type]

    expr = "ts_decay_linear(rank(close), 10)"
    mutated = agent.mutate_expression(expr, rejection_reasons=["SELF_CORRELATION"], limit=3)
    assert len(mutated) > 0
    for m in mutated:
        assert not m.startswith("group_neutralize(ts_decay_linear(")


def test_mutate_forwards_bounded_analysis_feedback_to_ast_mutation(monkeypatch) -> None:
    """Analysis feedback reaches the existing AST path without unbounded context."""
    catalog = default_catalog()
    compiler = ExpressionCompiler(catalog)
    agent = AlphaAgent(generator=DummyGenerator(catalog), catalog=catalog)  # type: ignore[arg-type]
    candidate = compiler.compile(candidate_id="cand-feedback", expression="rank(close)")
    captured: dict[str, object] = {}

    def structural_mutation(_engine, expression, *, failure_reasons, max_variants):
        captured["expression"] = expression
        captured["failure_reasons"] = list(failure_reasons or [])
        captured["max_variants"] = max_variants
        return ["rank(volume)"]

    monkeypatch.setattr(ASTGeneticEngine, "structural_mutation", structural_mutation)

    mutations = agent.mutate(
        candidate,
        rejection_reasons=["THRESHOLD_FAILED:sharpe"],
        reflection_feedback="feedback-" + "x" * 10_000,
        diagnostic_culprits=["culprit-" + "y" * 10_000],
        reflection_directives=["directive-" + "z" * 10_000],
    )

    assert mutations
    failure_reasons = captured["failure_reasons"]
    assert isinstance(failure_reasons, list)
    assert len(failure_reasons) <= 24
    joined = "\n".join(failure_reasons)
    assert "DIAGNOSTIC_CULPRIT:culprit-" in joined
    assert "REFLECTION_DIRECTIVE:directive-" in joined
    assert "ANALYZE_FEEDBACK:reflection_feedback: feedback-" in joined
    assert len(joined) < 3_000


def test_build_evaluation_reflection_feedback_high_turnover_guidance() -> None:
    """Ensure reflection feedback for HIGH_TURNOVER includes educational guidance."""
    feedback = build_evaluation_reflection_feedback(
        candidate_expr="rank((open - close) / (high - low))",
        metrics={"sharpe": 1.5, "turnover": 0.85, "fitness": 1.1},
        rejection_reasons=["HIGH_TURNOVER"],
    )

    assert "temporal smoothing" in feedback
    assert "regime-switching state persistence" in feedback
    assert "holding persistence" in feedback
    assert "Cross-sectional truncations" in feedback
