# tests/unit/test_llm_formula_sovereignty_pipeline.py
"""Unit tests for AST integrity, formula sovereignty, and diagnostic feedback in the refinement loop."""

from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock

from brain_research.agents.alpha_agent import AlphaAgent
from brain_research.domain.alpha import ExpressionCompiler, default_catalog
from brain_research.domain.models import AlphaCandidate
from brain_research.domain.models_core import CandidateStatus
from brain_research.domain.run_state import GraphStateModel
from brain_research.graph.nodes.expression_nodes import _static_validate
from brain_research.llm_contracts.refinement import (
    RefinedAlphaCandidate,
    SyntaxRepairResponse,
)


def test_static_validation_node_preserves_raw_expression() -> None:
    """Node _static_validate must NEVER mutate candidate.expression."""
    raw_unconstrained_expr = "divide(close, open)"
    cand = AlphaCandidate(
        candidate_id="cand-raw-1",
        expression=raw_unconstrained_expr,
        fingerprint="fp-1",
        status=CandidateStatus.GENERATED,
    )
    state = GraphStateModel(
        run_id="run-sovereignty-test",
        candidate=cand,
        candidate_batch=[cand],
        catalog=default_catalog(),
    )

    out = _static_validate(state)

    # Expression of candidate MUST remain exactly the raw string, NEVER auto-wrapped
    out_cand = out["candidate"]
    if isinstance(out_cand, dict):
        assert out_cand["expression"] == raw_unconstrained_expr
        assert out_cand["status"] == CandidateStatus.BLOCKED
    else:
        assert out_cand.expression == raw_unconstrained_expr
        assert out_cand.status == CandidateStatus.BLOCKED

    assert out["static_validation_failed"] is True
    assert any("UNCONSTRAINED_DIVIDE" in err for err in out["errors"])


def test_llm_refinement_self_repairs_unconstrained_denominator() -> None:
    """AlphaAgent prompts LLM with diagnostic hints when denominator is unconstrained, LLM self-repairs."""
    mock_client = MagicMock()
    mock_client.current_model_name = "test-model"

    # First call returns invalid expression: divide(sales, assets)
    # Second call (after receiving diagnostic feedback) returns: divide(sales, add(abs(assets), 0.001))
    call_count = 0

    def mock_complete_json(*args: Any, **kwargs: Any) -> Any:
        nonlocal call_count
        call_count += 1
        model_cls = kwargs["response_model"]
        if call_count == 1:
            return model_cls(
                refined_candidates=[
                    RefinedAlphaCandidate(
                        expression="divide(sales, assets)",
                        rationale="Unconstrained division",
                    )
                ],
            )
        else:
            # Verify that diagnostic feedback was passed into user prompt
            user_prompt = kwargs.get("user", "")
            assert (
                "UNCONSTRAINED" in user_prompt or "denominator" in user_prompt.lower()
            )
            if model_cls == SyntaxRepairResponse:
                return SyntaxRepairResponse(
                    expression="divide(sales, add(abs(assets), 0.001))"
                )
            return model_cls(
                refined_candidates=[
                    RefinedAlphaCandidate(
                        expression="divide(sales, add(abs(assets), 0.001))",
                        rationale="Safeguarded division",
                    )
                ],
            )

    mock_client.complete_json = mock_complete_json

    agent = AlphaAgent(client=mock_client)
    agent.compiler = ExpressionCompiler(default_catalog())

    parent_cand = AlphaCandidate(
        candidate_id="cand-parent",
        expression="rank(sales)",
        fingerprint="fp-parent",
        status=CandidateStatus.EVALUATED,
    )

    results = agent.refine_candidate_with_llm(
        candidate=parent_cand,
        rejection_reasons=["LOW_SHARPE"],
    )

    assert len(results) >= 1
    assert (
        results[0].expression == "divide(sales,add(abs(assets),0.001))"
        or results[0].expression == "divide(sales, add(abs(assets), 0.001))"
    )
    assert call_count >= 2


def test_llm_refinement_self_repairs_arity_mismatch() -> None:
    """AlphaAgent prompts LLM with diagnostic hints when operator arity fails, LLM self-repairs."""
    mock_client = MagicMock()
    mock_client.current_model_name = "test-model"

    call_count = 0

    def mock_complete_json(*args: Any, **kwargs: Any) -> Any:
        nonlocal call_count
        call_count += 1
        model_cls = kwargs["response_model"]
        if call_count == 1:
            return model_cls(
                refined_candidates=[
                    RefinedAlphaCandidate(
                        expression="winsorize(close, 3)",
                        rationale="Bad arity",
                    )
                ],
            )
        else:
            user_prompt = kwargs.get("user", "")
            assert "ARITY" in user_prompt or "winsorize" in user_prompt
            if model_cls == SyntaxRepairResponse:
                return SyntaxRepairResponse(expression="winsorize(close)")
            return model_cls(
                refined_candidates=[
                    RefinedAlphaCandidate(
                        expression="winsorize(close)",
                        rationale="Fixed arity",
                    )
                ],
            )

    mock_client.complete_json = mock_complete_json

    agent = AlphaAgent(client=mock_client)
    agent.compiler = ExpressionCompiler(default_catalog())

    parent_cand = AlphaCandidate(
        candidate_id="cand-parent-2",
        expression="rank(close)",
        fingerprint="fp-parent-2",
        status=CandidateStatus.EVALUATED,
    )

    results = agent.refine_candidate_with_llm(
        candidate=parent_cand,
        rejection_reasons=["LOW_SHARPE"],
    )

    assert len(results) >= 1
    assert "winsorize(close)" in results[0].expression
    assert call_count >= 2
