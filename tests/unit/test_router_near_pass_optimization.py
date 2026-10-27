from __future__ import annotations

from brain_research.domain.evaluation_submission import EvaluationPolicy
from brain_research.domain.models import AlphaCandidate, ExperimentDecision
from brain_research.domain.models_execution import EvaluationDecision, SimulationResult
from brain_research.domain.run_state import GraphStateModel
from brain_research.graph.nodes.persistence_routes import _route_after_research_decision


def test_near_pass_candidate_routes_to_optimize_agent_before_new_hypothesis():
    cand = AlphaCandidate(
        candidate_id="cand-near-pass-1",
        expression="group_rank(subtract(zscore(volume), zscore(returns)), market)",
        fingerprint="fp-near-pass-1",
        lineage=["test"],
    )

    sim = SimulationResult(
        operation_key="sim-op-1",
        candidate_id=cand.candidate_id,
        status="SUCCEEDED",
        execution_mode="REAL",
        alpha_id="alpha-2rw6",
        expression=cand.expression,
        metrics={
            "sharpe": 1.53,
            "fitness": 0.97,
            "turnover": 0.348,
            "pnl": 6966899.0,
            "returns": 0.141,
        },
    )

    ev = EvaluationDecision(
        candidate_id=cand.candidate_id,
        policy_version="eval-v1",
        passed=False,
        rejection_reasons=["THRESHOLD_FAILED:fitness"],
        scorecard=sim.metrics,
    )

    state_model = GraphStateModel(
        run_id="run-test-router",
        candidate=cand,
        simulation=sim,
        evaluation=ev,
        evaluation_policy=EvaluationPolicy(
            version="eval-v1", min_sharpe=1.25, min_fitness=1.00
        ),
        research_decision=ExperimentDecision.NEW_HYPOTHESIS,
    )

    route = _route_after_research_decision(state_model.model_dump(mode="json"))
    assert route == "optimize_agent", f"Expected optimize_agent, got {route}"


def test_already_optimized_candidate_routes_to_research_agent():
    cand = AlphaCandidate(
        candidate_id="cand-near-pass-2",
        expression="group_rank(subtract(zscore(volume), zscore(returns)), market)",
        fingerprint="fp-near-pass-2",
        lineage=["test"],
    )

    sim = SimulationResult(
        operation_key="sim-op-2",
        candidate_id=cand.candidate_id,
        status="SUCCEEDED",
        execution_mode="REAL",
        alpha_id="alpha-2rw6-opt",
        expression=cand.expression,
        metrics={
            "sharpe": 1.53,
            "fitness": 0.97,
            "turnover": 0.348,
            "pnl": 6966899.0,
            "returns": 0.141,
        },
    )

    ev = EvaluationDecision(
        candidate_id=cand.candidate_id,
        policy_version="eval-v1",
        passed=False,
        rejection_reasons=["THRESHOLD_FAILED:fitness"],
        scorecard=sim.metrics,
    )

    state_model = GraphStateModel(
        run_id="run-test-router",
        candidate=cand,
        simulation=sim,
        evaluation=ev,
        evaluation_policy=EvaluationPolicy(
            version="eval-v1", min_sharpe=1.25, min_fitness=1.00
        ),
        research_decision=ExperimentDecision.NEW_HYPOTHESIS,
    )

    state_dict = state_model.model_dump(mode="json")
    state_dict["optimization_report"] = {
        "candidate_id": cand.candidate_id,
        "dummy": True,
    }

    route = _route_after_research_decision(state_dict)
    assert route == "research_agent", f"Expected research_agent, got {route}"
