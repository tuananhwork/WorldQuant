"""Unit tests for Iteration 20 remediation: High Sharpe & PnL Alpha candidate optimization,

smoothing/neutralization wrapping, and simulation/submission gate alignment.
"""

from __future__ import annotations

from brain_research.agents.alpha_agent import AlphaAgent
from brain_research.application.optimizer import AlphaOptimizerEngine
from brain_research.domain.alpha import ExpressionCompiler, default_catalog
from brain_research.domain.models import (
    AlphaCandidate,
    EvaluationDecision,
    ExecutionMode,
    ExperimentDecision,
    ExternalOperationStatus,
    ResearchHypothesis,
    RunStatus,
    SimulationResult,
)
from brain_research.domain.transformations import wrap_high_sharpe_expression
from brain_research.graph.nodes.decision_nodes import _research_decision_impl
from brain_research.graph.nodes.decision_promotion import _submit_preflight_full
from brain_research.graph.state import GraphStateModel


def test_high_sharpe_candidate_remediation_expression_and_settings() -> None:
    catalog = default_catalog()
    compiler = ExpressionCompiler(catalog)
    # Candidate 9 representation: High PnL ($6.21M), High Sharpe (2.03), initial un-neutralized signal
    cand = compiler.compile(
        candidate_id="candidate-726bf6a9-f1bc9c",
        expression="multiply(multiply(reverse(cap), reverse(returns)), reverse(sales))",
        lineage=[],
        hypothesis_id="hyp-sector-rotation",
    )
    sim = SimulationResult(
        operation_key="op-cand9",
        candidate_id=cand.candidate_id,
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.REAL,
        metrics={"pnl": 6210584.0, "turnover": 0.8902, "sharpe": 2.03, "fitness": 0.76},
        checks=[{"name": "CONCENTRATED_WEIGHT", "result": "FAIL"}],
    )
    eval_dec = EvaluationDecision(
        candidate_id=cand.candidate_id,
        policy_version="v1",
        passed=False,
        scorecard={"sharpe": 2.03, "fitness": 0.76, "pnl": 6210584.0, "turnover": 0.8902},
        rejection_reasons=["CONCENTRATED_WEIGHT", "THRESHOLD_FAILED:fitness"],
    )
    hyp = ResearchHypothesis(
        hypothesis_id="hyp-sector-rotation",
        statement="Macro Sector Rotation Alpha",
    )

    state_model = GraphStateModel(
        run_id="run-iter20-test",
        candidate=cand,
        simulation=sim,
        evaluation=eval_dec,
        current_hypothesis=hyp,
        catalog=catalog,
    )

    result_state = _research_decision_impl(state_model.model_dump(mode="json"))
    merged = GraphStateModel.from_state({**state_model.model_dump(mode="json"), **result_state})

    assert merged.research_decision in (
        ExperimentDecision.MUTATE_CANDIDATE.value,
        ExperimentDecision.MUTATE_CANDIDATE,
    )
    # Check updated simulation settings for TOP3000, decay=4, truncation=0.05, pasteurization=ON, nan_handling=OFF
    settings = merged.simulation_settings or {}
    assert settings.get("universe") == "TOP3000"
    assert str(settings.get("decay")) == "4"
    assert settings.get("neutralization") == "SUBINDUSTRY"
    assert str(settings.get("truncation")) in ("0.05", "0.08")
    assert settings.get("pasteurization") == "ON"
    assert settings.get("nan_handling") == "OFF"

    mutated_cand = AlphaCandidate.model_validate(merged.candidate)
    assert "ts_decay_linear" in mutated_cand.expression
    assert "group_neutralize" in mutated_cand.expression
    assert "group_rank" in mutated_cand.expression


def test_alpha_agent_mutation_high_sharpe_wrapping() -> None:
    catalog = default_catalog()
    agent = AlphaAgent(generator=None, catalog=catalog)
    cand = agent.compiler.compile(
        candidate_id="cand-high-sharpe-10",
        expression="multiply(reverse(cap), reverse(returns))",
        lineage=[],
        hypothesis_id="hyp-1",
    )
    mutations = agent.mutate(
        cand,
        rejection_reasons=["CONCENTRATED_WEIGHT", "FITNESS_BELOW_THRESHOLD"],
        metrics={"pnl": 5620654.0, "sharpe": 1.71, "turnover": 0.5070, "fitness": 0.81},
        limit=3,
    )

    assert len(mutations) > 0
    first_expr = mutations[0].expression
    assert "ts_decay_linear" in first_expr
    assert "group_neutralize" in first_expr
    assert "group_rank" in first_expr


def test_wrap_high_sharpe_expression_helper() -> None:
    catalog = default_catalog()
    raw_expr = "multiply(reverse(cap), reverse(returns))"
    wrapped = wrap_high_sharpe_expression(raw_expr, decay=4, group="subindustry", catalog=catalog)
    assert wrapped.startswith("ts_decay_linear(group_neutralize(group_rank(")
    assert ",4)" in wrapped or ", 4)" in wrapped


def test_optimizer_high_sharpe_variant_generation() -> None:
    catalog = default_catalog()
    optimizer = AlphaOptimizerEngine(catalog=catalog)
    expr = "multiply(reverse(cap), reverse(returns))"
    variants = optimizer.generate_optimization_variants(expr)
    assert len(variants) > 0
    assert any("ts_decay_linear(group_neutralize(group_rank(" in v for v in variants)


def test_remediated_alpha_submission_readiness_cert() -> None:
    catalog = default_catalog()
    compiler = ExpressionCompiler(catalog)
    cand = compiler.compile(
        candidate_id="cand-remediated-final",
        expression="ts_decay_linear(group_neutralize(group_rank(multiply(reverse(cap), reverse(returns)), subindustry), subindustry), 4)",
        lineage=["settings_mutation"],
        hypothesis_id="hyp-1",
    )
    sim = SimulationResult(
        operation_key="op-final",
        candidate_id=cand.candidate_id,
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.REAL,
        metrics={"pnl": 5800000.0, "turnover": 0.21, "sharpe": 1.75, "fitness": 1.35},
        checks=[{"name": "CONCENTRATED_WEIGHT", "result": "PASS"}],
    )
    eval_dec = EvaluationDecision(
        candidate_id=cand.candidate_id,
        policy_version="v1",
        passed=True,
        scorecard={"sharpe": 1.75, "fitness": 1.35, "pnl": 5800000.0, "turnover": 0.21},
        rejection_reasons=[],
    )

    state_model = GraphStateModel(
        run_id="run-remediated-sub",
        candidate=cand,
        simulation=sim,
        evaluation=eval_dec,
        catalog=catalog,
    )
    state_model.policy.autonomous_submit_enabled = True
    state_model.policy.submit_contract_verified = True

    preflight_res = _submit_preflight_full(state_model.model_dump(mode="json"))
    merged = GraphStateModel.from_state({**state_model.model_dump(mode="json"), **preflight_res})
    assert merged.status == RunStatus.RUNNING.value
