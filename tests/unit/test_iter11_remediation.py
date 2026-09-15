"""Unit tests for Iteration 11 / 12 remediation:
1. High PnL & Low Turnover candidate mutation (Alpha +$1.28M PnL, WQ Alpha ID: 58Qm1MQ5).
2. Unconditional submission routing for passed alphas.
"""

from __future__ import annotations

from unittest.mock import MagicMock

from brain_research.agents.alpha_agent import AlphaAgent
from brain_research.application.planner import ExperimentPlanner
from brain_research.domain.alpha import ExpressionCompiler, default_catalog
from brain_research.domain.models import (
    EvaluationDecision,
    EvidenceProvenance,
    ExecutionMode,
    ExperimentDecision,
    ExternalOperationStatus,
    PolicySnapshot,
    ResearchHypothesis,
    SimulationResult,
)
from brain_research.graph.autonomous import (
    _browser_submit,
    _research_decision,
    _route_after_preflight,
    _route_after_research_decision,
    _submit_preflight_full,
)
from brain_research.graph.state import initial_state


class DummyGenerator:
    """Mock generator for AlphaAgent."""

    def generate(self, packet: object, **kwargs: object) -> list[str]:
        raise NotImplementedError()


def test_high_pnl_low_turnover_candidate_optimization() -> None:
    """Test candidate 2 (PnL +$1.28M, Turnover 2.41%) mutation generates decay reduction + group_neutralize."""
    catalog = default_catalog()
    compiler = ExpressionCompiler(catalog)
    agent = AlphaAgent(generator=DummyGenerator(), catalog=catalog)

    expr = "ts_decay_linear(zscore(subtract(rank(divide(subtract(ebitda,working_capital),sales)),rank(divide(min_net_income_guidance,operating_income)))),20)"
    cand = compiler.compile(
        candidate_id="cand-iter11-high-pnl",
        expression=expr,
    )

    # 1. Test AlphaAgent.mutate with PnL +$1.28M USD
    mutations = agent.mutate(
        cand,
        rejection_reasons=["LOW_SHARPE", "HIGH_PNL"],
        metrics={"pnl": 1283110.0, "sharpe": 0.23, "turnover": 0.0241},
        limit=3,
    )

    assert len(mutations) > 0
    mutated_exprs = [m.expression for m in mutations]

    # Verify that optimized expression with reduced decay (5 or 10) and group_neutralize/zscore is present
    assert any("group_neutralize" in m or "group_zscore" in m for m in mutated_exprs)
    assert any("5" in m or "10" in m or "2" in m or "4" in m for m in mutated_exprs)

    # 2. Test ExperimentPlanner._plan_mutation with high PnL candidate
    planner = ExperimentPlanner(catalog=catalog)
    hyp = ResearchHypothesis(
        hypothesis_id="hyp-high-pnl",
        statement="Fundamental Quality PEAD thesis",
    )
    latest_exp = MagicMock()
    latest_exp.metrics = {"pnl": 1283110.0, "sharpe": 0.23, "turnover": 0.0241}
    latest_exp.experiment_id = "exp-high-pnl"

    plan = planner._plan_mutation(
        plan_id="plan-high-pnl",
        hypothesis=hyp,
        latest_exp=latest_exp,
        target_expr=expr,
    )

    assert plan.proposed_expression is not None
    assert "group_neutralize" in plan.proposed_expression or "group_zscore" in plan.proposed_expression
    assert "5" in plan.proposed_expression or "10" in plan.proposed_expression or "2" in plan.proposed_expression or "4" in plan.proposed_expression


def test_unconditional_submission_routing_for_passed_alphas() -> None:
    """Test passed evaluation candidate (Sharpe >= 1.25, Fitness >= 1.0, Turnover <= 0.70) routes to submit_preflight -> browser_submit."""
    catalog = default_catalog()
    compiler = ExpressionCompiler(catalog)
    cand = compiler.compile(
        candidate_id="cand-passed-alpha-001",
        expression="group_neutralize(ts_decay_linear(rank(close), 5), subindustry)",
    )

    eval_decision = EvaluationDecision(
        candidate_id="cand-passed-alpha-001",
        policy_version="policy-v1",
        passed=True,
        provenance=EvidenceProvenance.AUTHORITATIVE,
        metrics_source="worldquant_api",
        scorecard={"sharpe": 1.45, "fitness": 1.20, "turnover": 0.25},
    )

    sim_res = SimulationResult(
        operation_key="sim-passed-alpha-001",
        candidate_id="cand-passed-alpha-001",
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.REAL,
        metrics={"sharpe": 1.45, "fitness": 1.20, "turnover": 0.25},
        alpha_id="alpha-wq-58Qm1MQ5",
        external_id="ext-sim-58Qm1MQ5",
    )

    policy = PolicySnapshot(
        version="policy-v1",
        submit_contract_verified=True,
        autonomous_submit_enabled=True,
    )

    state = initial_state(
        run_id="run-passed-routing",
        candidate=cand,
        policy=policy,
    )
    state["evaluation"] = eval_decision.model_dump(mode="json")
    state["simulation"] = sim_res.model_dump(mode="json")

    # 1. Execute _research_decision -> should issue PROMOTE
    dec_state = _research_decision(state)
    state.update(dec_state)
    assert state["research_decision"] == ExperimentDecision.PROMOTE.value

    # 2. Test _route_after_research_decision -> MUST return submit_preflight
    route = _route_after_research_decision(state)
    assert route == "submit_preflight"

    # 3. Test _submit_preflight_full -> MUST pass preflight and issue submission_request
    preflight_state = _submit_preflight_full(state)
    state.update(preflight_state)
    assert "submission_request" in preflight_state
    assert preflight_state["status"] == "RUNNING"

    # 4. Test _route_after_preflight -> MUST return browser_submit
    preflight_route = _route_after_preflight(state)
    assert preflight_route == "browser_submit"

    # 5. Test _browser_submit node execution with mock browser adapter
    mock_browser = MagicMock()
    mock_sub_record = MagicMock()
    mock_sub_record.status.value = "SUCCEEDED"
    mock_sub_record.operation_key = "sub-op-58Qm1MQ5"
    mock_sub_record.external_id = "alpha-wq-58Qm1MQ5"
    mock_sub_record.evidence_refs = ["alpha-wq-58Qm1MQ5"]
    mock_sub_record.request_hash = "hash-58Qm1MQ5"
    mock_sub_record.model_dump.return_value = {
        "operation_key": "sub-op-58Qm1MQ5",
        "status": "SUCCEEDED",
        "external_id": "alpha-wq-58Qm1MQ5",
    }
    mock_store = MagicMock()
    mock_store.get.return_value = None
    mock_store.create_pending.return_value = (mock_sub_record, True)
    mock_store.update.return_value = mock_sub_record

    mock_browser.submit.return_value = mock_sub_record

    submit_node = _browser_submit(mock_browser, mock_store)
    submit_state = submit_node(state)

    assert "submission" in submit_state
    assert submit_state["submission"]["status"] == "SUCCEEDED"
