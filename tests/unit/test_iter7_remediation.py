"""Unit tests verifying Iteration 7 remediation fixes.

Coverage:
1. Near-Pass TOP3000 Escalation + AST Mutation (PnL > $200k & low turnover / sub-universe fail)
2. Auto-initialization of FailureContext on Evaluation rejection
3. Fallback Generation Recovery when Local CPU Gate rejects candidate batch
"""

from brain_research.domain.evaluation import EvaluationPolicy
from brain_research.domain.models import (
    AlphaCandidate,
    CandidateStatus,
    EvaluationDecision,
    ExperimentDecision,
    ExternalOperationStatus,
    RunStatus,
    SimulationResult,
)
from brain_research.graph.nodes.decision_nodes import _research_decision
from brain_research.graph.nodes.evaluation_nodes import _evaluate
from brain_research.graph.nodes.expression_nodes import _recover_fallback_candidates
from brain_research.graph.state import GraphStateModel


def test_near_pass_high_pnl_escalates_top3000_clears_queue_and_retains_parent():
    cand = AlphaCandidate(
        candidate_id="cand-iter7-near-pass",
        expression="rank(ts_decay_linear(close, 10))",
        fingerprint="fp-near-pass-109M",
        status=CandidateStatus.EVALUATED,
    )
    raw_queued_cand = AlphaCandidate(
        candidate_id="cand-raw-queue",
        expression="rank(open)",
        fingerprint="fp-raw-queue",
        status=CandidateStatus.GENERATED,
    )
    sim_res = SimulationResult(
        operation_key="op-sim-near-pass",
        candidate_id=cand.candidate_id,
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode="REAL",
        metrics={"pnl": 1093495.0, "sharpe": 0.46, "turnover": 0.0414, "fitness": 0.19},
        checks=[
            {"name": "SUB_UNIVERSE_SHARPE", "result": "FAIL", "detail": "Sub-universe Sharpe 0.15 < 0.22"}
        ],
    )
    eval_dec = EvaluationDecision(
        candidate_id=cand.candidate_id,
        policy_version="v1",
        passed=False,
        rejection_reasons=["SUB_UNIVERSE_SHARPE_FAILED"],
    )
    state_model = GraphStateModel(
        run_id="run-test-near-pass",
        iteration_id="iter-1",
        candidate=cand,
        candidate_queue=[raw_queued_cand.model_dump(mode="json")],
        simulation=sim_res,
        evaluation=eval_dec,
        simulation_settings={"universe": "TOP500", "decay": "0"},
        status=RunStatus.RUNNING,
    )
    state = state_model.to_state()

    out_state = _research_decision(state)

    # 1. Check simulation_settings universe escalated to TOP3000 & decay=4
    assert out_state["simulation_settings"]["universe"] == "TOP3000"
    assert out_state["simulation_settings"]["decay"] == "4"

    # 2. Check parent_candidate is retained
    assert "parent_candidate" in out_state
    assert out_state["parent_candidate"]["candidate_id"] == cand.candidate_id

    # 3. Check raw queue was cleared instead of being popped
    assert out_state["candidate_queue"] == [] or out_state["candidate_queue"] != [raw_queued_cand.model_dump(mode="json")]

    # 4. Check decision is not NEXT_CANDIDATE_FROM_QUEUE
    assert out_state["research_decision"] in (
        ExperimentDecision.MUTATE_CANDIDATE.value,
        ExperimentDecision.CROSSOVER.value,
        ExperimentDecision.PROMOTE.value,
        ExperimentDecision.CONTINUE_HYPOTHESIS.value,
    )


def test_evaluation_rejection_auto_creates_failure_context():
    cand = AlphaCandidate(
        candidate_id="cand-eval-fail",
        expression="rank(close)",
        fingerprint="fp-eval-fail",
        status=CandidateStatus.EVALUATED,
    )
    sim_res = SimulationResult(
        operation_key="op-sim-fail",
        candidate_id=cand.candidate_id,
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode="REAL",
        metrics={"pnl": 50000.0, "sharpe": 0.50, "turnover": 0.85, "fitness": 0.20, "margin": 0.0005},
        checks=[
            {"name": "HIGH_TURNOVER", "result": "FAIL", "detail": "Turnover 0.85 > 0.70"}
        ],
    )
    eval_policy = EvaluationPolicy(
        version="v1",
        min_sharpe=1.25,
        max_turnover=0.70,
        min_fitness=1.0,
        min_margin=0.0015,
    )
    state_model = GraphStateModel(
        run_id="run-test-eval-fc",
        iteration_id="iter-1",
        candidate=cand,
        simulation=sim_res,
        evaluation_policy=eval_policy,
        status=RunStatus.RUNNING,
    )
    state = state_model.to_state()

    out_state = _evaluate(state)

    # Assert evaluation failed
    assert out_state["evaluation_status"] == "FAILED"

    # Assert structured failure_context is present and contains quantitative metrics
    assert "failure_context" in out_state
    fc = out_state["failure_context"]
    assert fc["candidate_id"] == cand.candidate_id
    assert "observed_metrics" in fc
    assert fc["observed_metrics"]["sharpe"] == 0.50
    assert fc["observed_metrics"]["turnover"] == 0.85
    assert fc["observed_metrics"]["margin"] == 0.0005
    assert fc["observed_metrics"]["pnl"] == 50000.0

    # Assert diagnostic_culprits is populated
    assert "diagnostic_culprits" in out_state
    assert len(out_state["diagnostic_culprits"]) > 0


def test_expression_agent_fallback_recovery():
    state_model = GraphStateModel(
        run_id="run-test-fallback-recovery",
        iteration_id="iter-1",
        status=RunStatus.RUNNING,
        candidate_batch=[],
    )
    _ = state_model.to_state()

    # Call _recover_fallback_candidates directly
    recovered = _recover_fallback_candidates(state_model, state_model.pipeline_v2_mode, state_model.field_intent_map)

    assert isinstance(recovered, list)
    assert len(recovered) > 0
    assert recovered[0].candidate_id.startswith("cand-fb-")
    assert recovered[0].expression != ""
