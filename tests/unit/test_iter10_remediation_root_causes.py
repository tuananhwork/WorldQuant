"""Unit tests verifying Root Causes 1, 2, and 3 remediation for Iteration 10."""

from brain_research.agents.alpha_agent import AlphaAgent
from brain_research.application.pipeline_contracts import (
    ExpressionFeasibilityGate,
    FieldIntentMapper,
    semantic_signature,
)
from brain_research.domain.alpha import ExpressionCompiler, default_catalog
from brain_research.domain.models import (
    CanonicalHypothesisCard,
    ExpectedDirection,
    TransferabilityStatus,
)


def test_root_cause_1_lookback_window_parameter_fingerprinting():
    """Verify that different lookback window parameters produce distinct semantic signatures."""
    expr1 = "ts_mean(subtract(rank(subtract(divide(operating_income,assets),divide(working_capital,assets))),rank(subtract(divide(ebitda,sales),divide(min_net_income_guidance,sales)))), 20)"
    expr2 = "ts_mean(subtract(rank(subtract(divide(operating_income,assets),divide(working_capital,assets))),rank(subtract(divide(ebitda,sales),divide(min_net_income_guidance,sales)))), 10)"
    expr3 = "ts_mean(subtract(rank(subtract(divide(operating_income,assets),divide(working_capital,assets))),rank(subtract(divide(ebitda,sales),divide(min_net_income_guidance,sales)))), 5)"

    sig1 = semantic_signature(expr1)
    sig2 = semantic_signature(expr2)
    sig3 = semantic_signature(expr3)

    assert sig1 != sig2
    assert sig2 != sig3
    assert sig1 != sig3


def test_root_cause_2_group_neutralization_shorter_lookback_tuning():
    """Verify candidate with high PnL (+$1.62M) or Sharpe >= 0.40 & Turnover < 0.15 generates reduced lookback + group_neutralize variants."""
    cat = default_catalog()
    compiler = ExpressionCompiler(cat)
    agent = AlphaAgent(generator=None, catalog=cat)

    expr_cand2 = "ts_mean(subtract(rank(subtract(divide(operating_income,assets),divide(working_capital,assets))),rank(subtract(divide(ebitda,sales),divide(min_net_income_guidance,sales)))), 20)"
    cand2 = compiler.compile(
        candidate_id="cand-2",
        expression=expr_cand2,
    )

    metrics = {
        "pnl": 1623678.0,
        "sharpe": 0.56,
        "fitness": 0.29,
        "turnover": 0.0155,
        "returns": 0.0328,
    }
    rejection_reasons = ["LOW_SUB_UNIVERSE_SHARPE"]

    mutated = agent.mutate(
        cand2,
        rejection_reasons=rejection_reasons,
        metrics=metrics,
        limit=5,
    )

    mutated_exprs = [m.expression for m in mutated]
    target_5 = "group_neutralize(ts_mean(subtract(rank(subtract(divide(operating_income,assets),divide(working_capital,assets))),rank(subtract(divide(ebitda,sales),divide(min_net_income_guidance,sales)))), 5), subindustry)"

    val_target = compiler.validate(target_5)
    assert val_target.valid

    # Check that group_neutralize with reduced window 5 is present
    has_target = any("group_neutralize(" in e and "5)" in e and "subindustry" in e for e in mutated_exprs)
    assert has_target, f"Expected group_neutralize with window 5 in mutated expressions, got {mutated_exprs}"


def test_root_cause_3_preserve_required_intents_in_mutation():
    """Verify that mutation preserves 100% of required intents from the hypothesis card."""
    cat = default_catalog()
    compiler = ExpressionCompiler(cat)
    agent = AlphaAgent(generator=None, catalog=cat)

    card = CanonicalHypothesisCard(
        hypothesis_id="hyp-1",
        goal_id="goal-1",
        lineage_id="lineage-1",
        statement="Analyst estimates and sentiment drift predict returns",
        economic_mechanism="Analyst estimates and sentiment",
        expected_direction=ExpectedDirection.POSITIVE,
        holding_horizon_days=20,
        required_intents=["analyst_estimates", "sentiment_score"],
        target_region="USA",
        target_universe="TOP3000",
        transferability_status=TransferabilityStatus.DIRECT,
        supporting_claim_ids=["claim-1"],
    )

    parent_expr = "multiply(rank(ts_av_diff(sales_estimate_count_2, 5)), zscore(ts_zscore(sent_buzz, 10)))"
    val = compiler.validate(parent_expr)
    assert val.valid

    cand = compiler.compile(
        candidate_id="cand-1",
        expression=parent_expr,
    )

    intent_map = FieldIntentMapper(cat).map(card)
    gate = ExpressionFeasibilityGate(cat)

    mutated = agent.mutate(
        cand,
        rejection_reasons=["LOW_SHARPE"],
        hypothesis_card=card,
        limit=5,
    )

    for m in mutated:
        gate_res = gate.check(card, m.expression, field_intent_map=intent_map)
        assert gate_res.passed or not gate_res.coverage.missing_intents, (
            f"Mutated expression '{m.expression}' lost required intents: {gate_res.coverage.missing_intents}"
        )
