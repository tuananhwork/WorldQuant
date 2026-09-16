"""Unit tests for Iteration 12 audit remediation requirements."""

from __future__ import annotations

from datetime import datetime, timezone

from brain_research.application.research import ResearchPacketBuilder
from brain_research.domain.alpha import ExpressionCompiler, default_catalog
from brain_research.domain.models import (
    AlphaCandidate,
    EvidenceQuality,
    ExecutionMode,
    ExperimentDecision,
    ExternalOperationStatus,
    HypothesisStatus,
    ResearchHypothesis,
    SimulationResult,
)
from brain_research.domain.research import SourceArtifact
from brain_research.domain.transformations import (
    has_inner_subtree_mutation,
    transform_high_pnl_expression,
)
from brain_research.graph.nodes.decision_nodes import _research_decision_impl
from brain_research.graph.nodes.evaluation_nodes import EvaluationDecision
from brain_research.graph.nodes.planning_nodes import _planner_agent
from brain_research.graph.state import GraphStateModel


def test_has_inner_subtree_mutation_validation():
    orig = "sales * equity * assets"
    # Pure outer wrapper -> False
    outer_only = "group_neutralize(sales * equity * assets, subindustry)"
    assert not has_inner_subtree_mutation(orig, outer_only)

    # Inner decay smoothing + additive -> True
    inner_smoothed = "group_neutralize(group_rank(ts_decay_linear(sales, 10) + ts_decay_linear(equity, 10) + ts_decay_linear(assets, 10), subindustry), subindustry)"
    assert has_inner_subtree_mutation(orig, inner_smoothed)


def test_transform_high_pnl_expression():
    orig = "sales * equity * assets * net_income"
    transformed = transform_high_pnl_expression(orig, window=10, group="subindustry")
    assert "ts_decay_linear" in transformed
    assert "group_neutralize" in transformed
    assert "group_rank" in transformed


def test_decision_node_high_pnl_candidate_remediation():
    catalog = default_catalog()
    compiler = ExpressionCompiler(catalog)
    cand = compiler.compile(
        candidate_id="cand-high-pnl-1",
        expression="sales * equity * assets * net_income",
        lineage=[],
        hypothesis_id="hyp-1",
    )
    sim = SimulationResult(
        operation_key="op-1",
        candidate_id="cand-high-pnl-1",
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.REAL,
        metrics={"pnl": 1250000.0, "turnover": 0.04, "sharpe": 0.75, "fitness": 0.8},
    )
    eval_res = EvaluationDecision(
        candidate_id="cand-high-pnl-1",
        policy_version="v1",
        passed=False,
        scorecard={"sharpe": 0.75, "fitness": 0.8, "pnl": 1250000.0, "turnover": 0.04},
        rejection_reasons=["THRESHOLD_MISMATCH:sharpe<1.25"],
    )
    hyp = ResearchHypothesis(
        hypothesis_id="hyp-1",
        statement="High PnL fundamental multiplication signal",
        status=HypothesisStatus.ACTIVE,
    )

    state_model = GraphStateModel(
        run_id="run-test-high-pnl",
        candidate=cand,
        simulation=sim,
        evaluation=eval_res,
        current_hypothesis=hyp,
        simulation_settings={"universe": "TOP3000", "decay": "0", "neutralization": "NONE"},
        catalog=catalog,
    )

    result_state = _research_decision_impl(state_model.model_dump(mode="json"))
    merged_state = {**state_model.model_dump(mode="json"), **result_state}
    result_model = GraphStateModel.from_state(merged_state)

    assert result_model.research_decision in (
        ExperimentDecision.MUTATE_CANDIDATE.value,
        ExperimentDecision.MUTATE_CANDIDATE,
    )
    assert result_model.simulation_settings.get("universe") == "TOP3000"
    assert str(result_model.simulation_settings.get("decay")) == "4"
    assert result_model.simulation_settings.get("neutralization") == "SUBINDUSTRY"

    mutated_cand = AlphaCandidate.model_validate(result_model.candidate)
    assert "ts_decay_linear" in mutated_cand.expression
    assert "group_neutralize" in mutated_cand.expression
    assert ("group_rank" in mutated_cand.expression or has_inner_subtree_mutation(cand.expression, mutated_cand.expression))


def test_planner_agent_early_unsupported_data_gate():
    catalog = default_catalog()
    unsupported_hyp = ResearchHypothesis(
        hypothesis_id="hyp-unsupported-1",
        statement="Option volatility skew prediction on daily equities",
        target_intents=["option_implied_volatility_skew", "put_call_ratio_skew", "option_gamma_exposure"],
        status=HypothesisStatus.ACTIVE,
    )
    supported_hyp = ResearchHypothesis(
        hypothesis_id="hyp-supported-2",
        statement="Fundamental sales to equity ratio anomaly",
        target_intents=["sales", "equity"],
        status=HypothesisStatus.PROPOSED,
    )

    art = SourceArtifact(
        source_id="art-1",
        uri="https://export.arxiv.org/abs/2301.00001",
        tier="academic-paper",
        retrieved_at=datetime.now(timezone.utc),
        content_type="text/plain",
        sha256="0" * 64,
        byte_size=100,
        text="mock",
        evidence_quality=EvidenceQuality.CITED,
    )
    packet = ResearchPacketBuilder().build([art], "Options exploration")

    state_model = GraphStateModel(
        run_id="run-test-planner-gate",
        current_hypothesis=unsupported_hyp,
        hypotheses=[unsupported_hyp, supported_hyp],
        hypothesis_queue=[supported_hyp.model_dump(mode="json")],
        research_packet=packet,
        catalog=catalog,
    )

    planner_fn = _planner_agent()
    res_state = planner_fn(state_model.model_dump(mode="json"))
    merged_state = {**state_model.model_dump(mode="json"), **res_state}
    res_model = GraphStateModel.from_state(merged_state)

    assert res_model.current_hypothesis is not None
    assert res_model.current_hypothesis.statement == supported_hyp.statement
    assert res_model.current_hypothesis.hypothesis_id != unsupported_hyp.hypothesis_id

    unsupp_in_list = [h for h in res_model.hypotheses if h.statement == unsupported_hyp.statement][0]
    assert unsupp_in_list.status in (HypothesisStatus.UNSUPPORTED_DATA, HypothesisStatus.UNSUPPORTED_CATALOG_GATE)
