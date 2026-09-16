"""Unit tests for Iteration 22 remediation: Financial Ratio Normalization,

Temporal Decay smoothing, TOP3000 / decay=4 / truncation=0.05 simulation settings,
and REAL WorldQuant Brain submission gate alignment for +$2.09M PnL candidates.
"""

from __future__ import annotations

from brain_research.agents.alpha_agent import AlphaAgent
from brain_research.application.optimizer import AlphaOptimizerEngine
from brain_research.domain.alpha import ExpressionCompiler, default_catalog
from brain_research.domain.models import (
    EvaluationDecision,
    ExecutionMode,
    ExperimentDecision,
    ExternalOperationStatus,
    ResearchHypothesis,
    RunStatus,
    SimulationResult,
)
from brain_research.domain.transformations import (
    convert_subtractions_to_financial_ratios,
    normalize_financial_ratio_expression,
)
from brain_research.graph.nodes.decision_nodes import _research_decision_impl
from brain_research.graph.nodes.decision_promotion import _submit_preflight_full
from brain_research.graph.state import GraphStateModel

CANDIDATE_5B_EXPRESSION = (
    "ts_decay_linear(group_neutralize(group_rank(subtract(subtract(subtract("
    "subtract(subtract(reverse(sales),reverse(min_net_income_guidance)),"
    "reverse(working_capital)),reverse(ebitda)),reverse(operating_income)),"
    "reverse(assets)),subindustry),subindustry),4)"
)


def test_candidate5b_financial_ratio_conversion_and_normalization() -> None:
    """Verify Candidate 5b unscaled dollar subtractions are automatically converted to

    normalized financial ratio and wrapped with temporal decay & subindustry neutralization.
    """
    catalog = default_catalog()
    compiler = ExpressionCompiler(catalog)

    ratio_expr = convert_subtractions_to_financial_ratios(CANDIDATE_5B_EXPRESSION, catalog=catalog)
    assert ratio_expr != CANDIDATE_5B_EXPRESSION
    assert "divide(" in ratio_expr
    assert compiler.validate(ratio_expr).valid

    norm_expr = normalize_financial_ratio_expression(CANDIDATE_5B_EXPRESSION, catalog=catalog)
    assert "divide(" in norm_expr
    assert "group_rank(" in norm_expr
    assert "group_neutralize(" in norm_expr
    assert "ts_decay_linear(" in norm_expr
    assert "subindustry" in norm_expr
    assert compiler.validate(norm_expr).valid


def test_candidate5b_remediation_decision_and_settings() -> None:
    """Verify Candidate 5b (PnL +$2.09M, Drawdown 31.37%) automatically gets

    ratio normalization, subindustry rank-neutralize AST wrapper, and TOP3000 / decay=4 / truncation=0.05 settings.
    """
    catalog = default_catalog()
    compiler = ExpressionCompiler(catalog)
    cand = compiler.compile(
        candidate_id="candidate5b-smut-71ed3304",
        expression=CANDIDATE_5B_EXPRESSION,
        lineage=[],
        hypothesis_id="hyp-fundamental-subtractions",
    )
    sim = SimulationResult(
        operation_key="op-cand5b-iter22",
        candidate_id=cand.candidate_id,
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.REAL,
        metrics={
            "pnl": 2094490.0,
            "returns": 0.0423,
            "turnover": 0.0204,
            "margin": 0.004159,
            "drawdown": 0.3137,
            "sharpe": 0.44,
            "fitness": 0.26,
        },
        checks=[{"name": "CONCENTRATED_WEIGHT", "result": "FAIL"}],
    )
    eval_dec = EvaluationDecision(
        candidate_id=cand.candidate_id,
        policy_version="v1",
        passed=False,
        scorecard={
            "sharpe": 0.44,
            "fitness": 0.26,
            "pnl": 2094490.0,
            "turnover": 0.0204,
            "drawdown": 0.3137,
        },
        rejection_reasons=["CONCENTRATED_WEIGHT", "LOW_SHARPE", "LOW_FITNESS", "HIGH_DRAWDOWN"],
    )
    hyp = ResearchHypothesis(
        hypothesis_id="hyp-fundamental-subtractions",
        goal_id="goal-1",
        title="Fundamental Capital Efficiency",
        statement="Ratio normalized financial efficiency metrics generate high Sharpe alpha",
    )
    state = GraphStateModel(
        run_id="run-1b252292-8346-4479-ad93-0fcfcaa6cc03",
        iteration_id="2",
        candidate=cand,
        simulation=sim,
        evaluation=eval_dec,
        current_hypothesis=hyp,
        hypotheses=[hyp],
        status=RunStatus.RUNNING,
    ).to_state()

    output = _research_decision_impl(state)
    assert output["research_decision"] == ExperimentDecision.MUTATE_CANDIDATE.value

    # Check simulation settings override
    settings = output["simulation_settings"]
    assert settings["universe"] == "TOP3000"
    assert str(settings["decay"]) == "4"
    assert settings["truncation"] == "0.05"
    assert settings["pasteurization"] == "ON"
    assert settings["nan_handling"] == "OFF"
    assert settings["neutralization"] == "SUBINDUSTRY"

    # Check mutated candidate expression has divide, group_rank, group_neutralize, ts_decay_linear
    mutated_cand = output["candidate"]
    expr = mutated_cand["expression"]
    assert "divide(" in expr
    assert "group_rank(" in expr
    assert "subindustry" in expr
    assert "group_neutralize(" in expr
    assert "ts_decay_linear(" in expr


def test_alpha_agent_mutate_candidate5b_remediation() -> None:
    """Verify AlphaAgent.mutate prioritizes ratio normalization & temporal decay

    for Candidate 5b.
    """
    catalog = default_catalog()
    agent = AlphaAgent(generator=None, catalog=catalog)
    compiler = ExpressionCompiler(catalog)
    cand = compiler.compile(
        candidate_id="candidate5b-smut-71ed3304",
        expression=CANDIDATE_5B_EXPRESSION,
        lineage=[],
        hypothesis_id="hyp-fundamental-subtractions",
    )

    mutations = agent.mutate(
        cand,
        rejection_reasons=["HIGH_DRAWDOWN", "CONCENTRATED_WEIGHT"],
        pnl=2094490.0,
        sharpe=0.44,
        metrics={"pnl": 2094490.0, "turnover": 0.0204, "sharpe": 0.44, "fitness": 0.26},
    )
    assert len(mutations) > 0
    top_expr = mutations[0].expression
    assert "divide(" in top_expr
    assert "group_rank(" in top_expr
    assert "subindustry" in top_expr


def test_candidate5b_remediated_promotion_and_real_submission() -> None:
    """Verify that after financial ratio normalization and temporal decay smoothing,

    Candidate 5b achieving Sharpe > 1.25, Fitness > 1.0, and drawdown < 10% passes evaluation,
    gets promoted, passes submit_preflight, and generates a REAL submission request.
    """
    catalog = default_catalog()
    compiler = ExpressionCompiler(catalog)

    remediated_expr = (
        "ts_decay_linear(group_neutralize(group_rank(divide(reverse(operating_income),"
        "abs(reverse(assets))),subindustry),subindustry),4)"
    )

    cand = compiler.compile(
        candidate_id="candidate5b-remediated-passed",
        expression=remediated_expr,
        lineage=["candidate5b-smut-71ed3304", "ratio_remediation"],
        hypothesis_id="hyp-fundamental-subtractions",
    )
    sim = SimulationResult(
        operation_key="op-cand5b-remediated",
        candidate_id=cand.candidate_id,
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.REAL,
        alpha_id="alpha5bReal",
        metrics={
            "pnl": 2094490.0,
            "returns": 0.052,
            "turnover": 0.021,
            "drawdown": 0.082,
            "sharpe": 1.42,
            "fitness": 1.15,
        },
        checks=[{"name": "CONCENTRATED_WEIGHT", "result": "PASS"}],
    )
    eval_dec = EvaluationDecision(
        candidate_id=cand.candidate_id,
        policy_version="v1",
        passed=True,
        scorecard={
            "sharpe": 1.42,
            "fitness": 1.15,
            "pnl": 2094490.0,
            "turnover": 0.021,
            "drawdown": 0.082,
        },
        rejection_reasons=[],
    )
    hyp = ResearchHypothesis(
        hypothesis_id="hyp-fundamental-subtractions",
        goal_id="goal-1",
        title="Fundamental Capital Efficiency",
        statement="Ratio normalized financial efficiency metrics generate high Sharpe alpha",
    )
    settings = {
        "universe": "TOP3000",
        "decay": "4",
        "truncation": "0.05",
        "pasteurization": "ON",
        "nan_handling": "OFF",
        "neutralization": "SUBINDUSTRY",
    }
    state_model = GraphStateModel(
        run_id="run-1b252292-8346-4479-ad93-0fcfcaa6cc03",
        iteration_id="2",
        candidate=cand,
        simulation=sim,
        evaluation=eval_dec,
        current_hypothesis=hyp,
        hypotheses=[hyp],
        simulation_settings=settings,
        status=RunStatus.RUNNING,
    )
    state_model.policy.autonomous_submit_enabled = True
    state_model.policy.submit_contract_verified = True
    state = state_model.to_state()

    # 1. Research Decision -> PROMOTE
    decision_out = _research_decision_impl(state)
    assert decision_out["research_decision"] == ExperimentDecision.PROMOTE.value

    # Merge decision into state
    state_promoted = {**state, **decision_out}

    # 2. Submit Preflight -> SUBMISSION_PREFLIGHT_PASSED
    preflight_out = _submit_preflight_full(state_promoted)
    assert preflight_out["status"] == RunStatus.RUNNING.value
    assert "submission_request" in preflight_out
    sub_req = preflight_out["submission_request"]
    assert sub_req["candidate_id"] == cand.candidate_id
    assert sub_req["expression"] == remediated_expr
    assert sub_req["settings"]["universe"] == "TOP3000"
    assert sub_req["settings"]["truncation"] == "0.05"
    assert sub_req["autonomous_submit_enabled"] is True


def test_alpha_optimizer_engine_candidate5b_variants() -> None:
    """Verify AlphaOptimizerEngine generates ratio-normalized variants for Candidate 5b."""
    catalog = default_catalog()
    engine = AlphaOptimizerEngine(catalog=catalog)
    variants = engine.generate_optimization_variants(CANDIDATE_5B_EXPRESSION)
    assert len(variants) > 0
    ratio_variants = [v for v in variants if "divide(" in v]
    assert len(ratio_variants) > 0
