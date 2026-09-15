"""Unit tests for Iteration 8 Audit Remediation fixes."""

from __future__ import annotations

from brain_research.application.ast_validator import (
    StrictAstPreflightValidator,
    check_group_operator_unit_and_arity,
)
from brain_research.domain.models import (
    AlphaCandidate,
    CandidateExperiment,
    CandidateStatus,
    EvaluationDecision,
    ExecutionMode,
    ExperimentDecision,
    ExternalOperationStatus,
    ResearchHypothesis,
    RunStatus,
    SimulationResult,
)
from brain_research.graph.nodes.decision_nodes import _research_decision_impl
from brain_research.graph.nodes.persistence_nodes import _route_after_persist
from brain_research.graph.state import GraphState


def test_settings_mutation_fallback_on_mutation_empty_for_high_pnl() -> None:
    """High PnL candidate (> $200k) with MUTATION_EMPTY must trigger Settings Mutation fallback instead of abandoning hypothesis."""
    candidate = AlphaCandidate(
        candidate_id="cand-high-pnl-1",
        expression="multiply(rank(close), rank(volume))",
        fingerprint="fp-high-pnl-1",
        status=CandidateStatus.STATIC_VALID,
    )
    sim = SimulationResult(
        operation_key="op-high-pnl-1",
        candidate_id="cand-high-pnl-1",
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.REAL,
        metrics={"pnl": 8606680.0, "sharpe": 0.74, "fitness": 0.61, "turnover": 0.25},
        checks=[{"name": "CONCENTRATED_WEIGHT", "result": "FAIL"}],
    )
    eval_res = EvaluationDecision(
        candidate_id="cand-high-pnl-1",
        policy_version="1.0",
        passed=False,
        scorecard={"sharpe": 0.74, "fitness": 0.61},
        rejection_reasons=["CONCENTRATED_WEIGHT"],
    )
    hyp = ResearchHypothesis(
        hypothesis_id="hyp-1",
        goal_id="goal-1",
        title="High PnL Hypothesis",
        statement="High PnL Sentiment hypothesis",
    )
    exp = CandidateExperiment(experiment_id="exp-1", candidate=candidate, hypothesis_id="hyp-1")
    exps = [exp.model_dump(mode="json") for _ in range(4)]

    state: GraphState = {
        "run_id": "run-test-settings-mutation",
        "candidate": candidate.model_dump(mode="json"),
        "simulation": sim.model_dump(mode="json"),
        "evaluation": eval_res.model_dump(mode="json"),
        "current_hypothesis": hyp.model_dump(mode="json"),
        "hypotheses": [hyp.model_dump(mode="json")],
        "candidate_queue": [],
        "experiments": exps,
        "simulation_settings": {
            "region": "USA",
            "universe": "TOP500",
            "decay": "10",
            "neutralization": "NONE",
        },
        "status": RunStatus.RUNNING.value,
        "iteration_id": "iteration-1",
        "research_decision": ExperimentDecision.MUTATE_CANDIDATE.value,
    }

    result = _research_decision_impl(state)

    assert result["research_decision"] == ExperimentDecision.MUTATE_CANDIDATE.value
    assert result["next_candidate_queued"] is True
    assert result["simulation_settings"]["universe"] == "TOP3000"
    assert result["simulation_settings"]["decay"] == "4"
    assert result["simulation_settings"]["neutralization"] == "SUBINDUSTRY"
    cand_res = result["candidate"]
    assert "group_neutralize" in cand_res["expression"]
    assert "settings_mutation" in cand_res["lineage"]


def test_strict_ast_preflight_validator_group_operator_arity_and_units() -> None:
    """StrictAstPreflightValidator must reject group operators with invalid 2nd argument unit or invalid arity."""
    validator = StrictAstPreflightValidator()

    # 1. Valid group operator usage
    valid_expr1 = "group_neutralize(multiply(rank(close), rank(volume)), subindustry)"
    valid_expr2 = "group_rank(ts_mean(close, 10), sector)"
    val1, errs1 = validator.validate_expression(valid_expr1)
    val2, errs2 = validator.validate_expression(valid_expr2)
    assert val1 is True, f"Expected valid, got errors: {errs1}"
    assert val2 is True, f"Expected valid, got errors: {errs2}"

    # 2. Invalid 2nd argument unit (continuous financial field instead of group field)
    invalid_unit_expr = "group_neutralize(close, returns)"
    val_unit, errs_unit = validator.validate_expression(invalid_unit_expr)
    assert val_unit is False
    assert any("SEMANTIC_GROUP_OPERATOR_UNIT_MISMATCH" in err for err in errs_unit)

    # 3. Invalid arity (1 argument instead of 2 for group_rank)
    invalid_arity_expr = "group_rank(group_neutralize(close, sector))"
    val_arity, errs_arity = validator.validate_expression(invalid_arity_expr)
    assert val_arity is False
    assert any("OPERATOR_ARITY_MISMATCH" in err for err in errs_arity)

    # 4. Direct helper check
    has_err, err_msg = check_group_operator_unit_and_arity("group_zscore(close, 0.5)")
    assert has_err is True
    assert "SEMANTIC_GROUP_OPERATOR_UNIT_MISMATCH" in err_msg


def test_route_after_persist_re_research_when_hypothesis_queue_exhausted() -> None:
    """_route_after_persist must route to research_agent when hypothesis_queue is empty and hypotheses in turn are completed."""
    candidate = AlphaCandidate(
        candidate_id="cand-1",
        expression="rank(close)",
        fingerprint="fp-1",
        status=CandidateStatus.EVALUATED,
    )
    hyp1 = ResearchHypothesis(hypothesis_id="hyp-1", goal_id="goal-1", title="H1", statement="S1")
    hyp2 = ResearchHypothesis(hypothesis_id="hyp-2", goal_id="goal-1", title="H2", statement="S2")
    hyp3 = ResearchHypothesis(hypothesis_id="hyp-3", goal_id="goal-1", title="H3", statement="S3")
    exp1 = CandidateExperiment(experiment_id="exp-1", candidate=candidate, hypothesis_id="hyp-1")
    exp2 = CandidateExperiment(experiment_id="exp-2", candidate=candidate, hypothesis_id="hyp-2")

    state: GraphState = {
        "run_id": "run-re-research-test",
        "hypotheses": [hyp1.model_dump(mode="json"), hyp2.model_dump(mode="json"), hyp3.model_dump(mode="json")],
        "hypothesis_queue": [],
        "candidate_queue": [],
        "next_candidate_queued": False,
        "research_decision": ExperimentDecision.NEW_HYPOTHESIS.value,
        "status": RunStatus.RUNNING.value,
        "experiments": [exp1.model_dump(mode="json"), exp2.model_dump(mode="json")],
    }

    route = _route_after_persist(state)
    assert route == "research_agent"
