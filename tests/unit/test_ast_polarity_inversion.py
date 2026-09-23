from __future__ import annotations

from brain_research.domain.evaluation import invert_fastexpr_ast
from brain_research.domain.models import (
    AlphaCandidate,
    CandidateEvaluation,
    CandidateSimulation,
    ExternalOperationStatus,
)
from brain_research.graph.nodes.common import _alpha_inversion_is_warranted
from brain_research.graph.state import GraphStateModel


def test_invert_fastexpr_ast_subtraction():
    expr = "subtract(rank(implied_volatility_put_30), rank(implied_volatility_call_30))"
    inverted = invert_fastexpr_ast(expr)
    assert inverted == "subtract(rank(implied_volatility_call_30), rank(implied_volatility_put_30))"

    # Double inversion restores original
    restored = invert_fastexpr_ast(inverted)
    assert restored == expr


def test_invert_fastexpr_ast_nested_wrappers():
    expr = "group_neutralize(ts_decay_linear(subtract(rank(a), rank(b)), 20), industry)"
    inverted = invert_fastexpr_ast(expr)
    assert inverted == "group_neutralize(ts_decay_linear(subtract(rank(b), rank(a)), 20), industry)"


def test_invert_fastexpr_ast_multiplication_and_general():
    assert invert_fastexpr_ast("multiply(rank(close), -1)") == "rank(close)"
    assert invert_fastexpr_ast("multiply(-1, rank(close))") == "rank(close)"
    assert invert_fastexpr_ast("multiply(rank(close), -1.0)") == "rank(close)"
    assert invert_fastexpr_ast("-rank(close)") == "rank(close)"
    assert invert_fastexpr_ast("rank(sales)") == "subtract(1, rank(sales))"
    assert invert_fastexpr_ast("group_neutralize(sales, industry)") == "group_neutralize(multiply(sales, -1), industry)"


def test_alpha_inversion_warranted_lineage_protection():
    # Normal failed candidate with deep negative Sharpe -> warranted
    model = GraphStateModel(
        run_id="run-test-1",
        candidate=AlphaCandidate(candidate_id="cand-1", expression="rank(x)", fingerprint="fp-1", lineage=[]),
        simulation=CandidateSimulation(
            operation_key="op-1",
            candidate_id="cand-1",
            execution_mode="REAL",
            status=ExternalOperationStatus.SUCCEEDED,
            metrics={"sharpe": -1.5, "longCount": 500, "shortCount": 500, "turnover": 0.2},
        ),
        evaluation=CandidateEvaluation(
            candidate_id="cand-1",
            policy_version="v1",
            passed=False,
            rejection_reasons=["LOW_SHARPE"],
        ),
    )
    assert _alpha_inversion_is_warranted(model) is True

    # Already inverted candidate -> lineage protection prevents loop
    model_already_inverted = GraphStateModel(
        run_id="run-test-2",
        candidate=AlphaCandidate(candidate_id="cand-2", expression="rank(x)", fingerprint="fp-2", lineage=["cand-1", "automated_inversion"]),
        simulation=CandidateSimulation(
            operation_key="op-2",
            candidate_id="cand-2",
            execution_mode="REAL",
            status=ExternalOperationStatus.SUCCEEDED,
            metrics={"sharpe": -1.5, "longCount": 500, "shortCount": 500, "turnover": 0.2},
        ),
        evaluation=CandidateEvaluation(
            candidate_id="cand-2",
            policy_version="v1",
            passed=False,
            rejection_reasons=["LOW_SHARPE"],
        ),
    )
    assert _alpha_inversion_is_warranted(model_already_inverted) is False
