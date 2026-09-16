"""Unit tests for Iteration 21 remediation: Alpha Candidate 9 (+7.14M USD PnL) optimization,

AST group_rank(..., subindustry) neutralization wrapping, TOP3000/truncation=0.05 simulation settings,
and REAL WorldQuant Brain submission gate alignment.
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
from brain_research.graph.nodes.decision_nodes import _research_decision_impl
from brain_research.graph.nodes.decision_promotion import _submit_preflight_full
from brain_research.graph.state import GraphStateModel

CANDIDATE_9_EXPRESSION = (
    "group_neutralize(ts_mean(multiply(multiply(multiply(multiply(multiply(multiply("
    "reverse(ts_mean(sales,5)),reverse(ts_mean(min_net_income_guidance,5))),"
    "reverse(ts_mean(working_capital,5))),reverse(ts_mean(ebitda,5))),"
    "reverse(ts_mean(operating_income,5))),reverse(ts_mean(assets,5))),"
    "reverse(ts_mean(equity,5))),5),subindustry)"
)


def test_candidate9_remediation_expression_and_settings() -> None:
    """Verify Candidate 9 (PnL +$7.14M, Turnover 1.49%) automatically gets

    group_neutralize(group_rank(..., subindustry), subindustry) AST wrapper and
    TOP3000 / decay=4 / truncation=0.05 simulation settings.
    """
    catalog = default_catalog()
    compiler = ExpressionCompiler(catalog)
    cand = compiler.compile(
        candidate_id="candidated9-smut-7e5ebac4",
        expression=CANDIDATE_9_EXPRESSION,
        lineage=[],
        hypothesis_id="hyp-accruals-dupont",
    )
    sim = SimulationResult(
        operation_key="op-cand9-iter21",
        candidate_id=cand.candidate_id,
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.REAL,
        metrics={
            "pnl": 7141747.0,
            "returns": 0.1443,
            "turnover": 0.0149,
            "margin": 0.019328,
            "sharpe": 0.81,
            "fitness": 0.87,
        },
        checks=[{"name": "CONCENTRATED_WEIGHT", "result": "FAIL"}],
    )
    eval_dec = EvaluationDecision(
        candidate_id=cand.candidate_id,
        policy_version="v1",
        passed=False,
        scorecard={
            "sharpe": 0.81,
            "fitness": 0.87,
            "pnl": 7141747.0,
            "turnover": 0.0149,
        },
        rejection_reasons=["CONCENTRATED_WEIGHT", "LOW_SHARPE", "LOW_FITNESS"],
    )
    hyp = ResearchHypothesis(
        hypothesis_id="hyp-accruals-dupont",
        goal_id="goal-1",
        title="DuPont Margin Accruals",
        statement="Fundamental cash flow accruals drive long-term alpha",
    )
    state = GraphStateModel(
        run_id="run-01dd8b2c-c767-4391-9515-416318f97e75",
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

    # Check mutated candidate expression has group_rank inside group_neutralize
    mutated_cand = output["candidate"]
    expr = mutated_cand["expression"]
    assert "group_rank(" in expr
    assert "subindustry" in expr
    assert expr.startswith("group_neutralize(")


def test_alpha_agent_mutate_candidate9_remediation() -> None:
    """Verify AlphaAgent.mutate prioritizes group_neutralize(group_rank(...), subindustry)

    for Candidate 9.
    """
    catalog = default_catalog()
    agent = AlphaAgent(generator=None, catalog=catalog)
    compiler = ExpressionCompiler(catalog)
    cand = compiler.compile(
        candidate_id="candidated9-smut-7e5ebac4",
        expression=CANDIDATE_9_EXPRESSION,
        lineage=[],
        hypothesis_id="hyp-accruals-dupont",
    )

    mutations = agent.mutate(
        cand,
        rejection_reasons=["CONCENTRATED_WEIGHT"],
        pnl=7141747.0,
        sharpe=0.81,
        metrics={"pnl": 7141747.0, "turnover": 0.0149, "sharpe": 0.81, "fitness": 0.87},
    )
    assert len(mutations) > 0
    top_expr = mutations[0].expression
    assert "group_rank(" in top_expr
    assert "subindustry" in top_expr
    assert top_expr.startswith("group_neutralize(")


def test_candidate9_post_optimization_promotion_and_real_submission() -> None:
    """Verify that after AST group_rank wrapping and TOP3000 / truncation=0.05 settings,

    Candidate 9 achieving Sharpe 1.35 and Fitness 1.20 passes evaluation,
    gets promoted, passes submit_preflight, and generates a REAL submission request.
    """
    catalog = default_catalog()
    compiler = ExpressionCompiler(catalog)

    opt_expr = (
        "group_neutralize(group_rank(multiply(multiply(multiply(multiply(multiply("
        "multiply(reverse(ts_mean(sales,5)),reverse(ts_mean(min_net_income_guidance,5))),"
        "reverse(ts_mean(working_capital,5))),reverse(ts_mean(ebitda,5))),"
        "reverse(ts_mean(operating_income,5))),reverse(ts_mean(assets,5))),"
        "reverse(ts_mean(equity,5))),subindustry),subindustry)"
    )

    cand = compiler.compile(
        candidate_id="candidated9-opt-passed",
        expression=opt_expr,
        lineage=["candidated9-smut-7e5ebac4", "settings_mutation"],
        hypothesis_id="hyp-accruals-dupont",
    )
    sim = SimulationResult(
        operation_key="op-cand9-opt",
        candidate_id=cand.candidate_id,
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.REAL,
        alpha_id="akbkWPOv",
        metrics={
            "pnl": 7141747.0,
            "returns": 0.1443,
            "turnover": 0.018,
            "sharpe": 1.35,
            "fitness": 1.20,
        },
        checks=[{"name": "CONCENTRATED_WEIGHT", "result": "PASS"}],
    )
    eval_dec = EvaluationDecision(
        candidate_id=cand.candidate_id,
        policy_version="v1",
        passed=True,
        scorecard={
            "sharpe": 1.35,
            "fitness": 1.20,
            "pnl": 7141747.0,
            "turnover": 0.018,
        },
        rejection_reasons=[],
    )
    hyp = ResearchHypothesis(
        hypothesis_id="hyp-accruals-dupont",
        goal_id="goal-1",
        title="DuPont Margin Accruals",
        statement="Fundamental cash flow accruals drive long-term alpha",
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
        run_id="run-01dd8b2c-c767-4391-9515-416318f97e75",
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
    assert sub_req["expression"] == opt_expr
    assert sub_req["settings"]["universe"] == "TOP3000"
    assert sub_req["settings"]["truncation"] == "0.05"
    assert sub_req["autonomous_submit_enabled"] is True


def test_alpha_optimizer_engine_candidate9_variants() -> None:
    """Verify AlphaOptimizerEngine generates group_neutralize(group_rank(...), subindustry)

    variant for Candidate 9.
    """
    catalog = default_catalog()
    engine = AlphaOptimizerEngine(catalog=catalog)
    variants = engine.generate_optimization_variants(CANDIDATE_9_EXPRESSION)
    assert len(variants) > 0
    group_rank_variants = [v for v in variants if "group_rank(" in v and "subindustry" in v]
    assert len(group_rank_variants) > 0
