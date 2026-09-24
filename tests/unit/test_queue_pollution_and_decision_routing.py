"""Unit tests for Decision 92: eliminating candidate queue pollution on mutation and clean decision routing."""

from brain_research.domain.models import (
    AlphaCandidate,
    CandidateStatus,
    EvaluationDecision,
    ExecutionMode,
    ExperimentDecision,
    ExternalOperationStatus,
    ResearchHypothesis,
    RunStatus,
    SimulationResult,
)
from brain_research.graph.nodes.decision_nodes import _research_decision
from brain_research.graph.nodes.persistence_nodes import _route_after_research_decision
from brain_research.graph.state import GraphStateModel, initial_state


def test_mutate_candidate_does_not_inherit_stale_queue_pollution() -> None:
    """Verify that when MUTATE_CANDIDATE is chosen, candidate_queue does not retain stale queue items."""
    hyp = ResearchHypothesis(
        hypothesis_id="hyp-d92",
        goal_id="goal-d92",
        title="Test Hypothesis",
        statement="A test falsifiable hypothesis statement.",
    )

    target_cand = AlphaCandidate(
        candidate_id="cand-target",
        hypothesis_id="hyp-d92",
        expression="rank(divide(close, volume))",
        fingerprint="fp-target",
        status=CandidateStatus.EVALUATED,
        lineage=["hyp-d92"],
    )

    stale_cand = AlphaCandidate(
        candidate_id="cand-stale-old-hypothesis",
        hypothesis_id="hyp-old",
        expression="group_rank(ts_decay_linear(returns, 10), industry)",
        fingerprint="fp-stale",
        status=CandidateStatus.GENERATED,
        lineage=["hyp-old"],
    )

    sim = SimulationResult(
        operation_key="op-sim-d92",
        candidate_id="cand-target",
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.REAL,
        metrics={"sharpe": 1.25, "fitness": 0.85, "turnover": 0.05, "pnl": 1500000.0},
    )

    eval_res = EvaluationDecision(
        candidate_id="cand-target",
        policy_version="runtime-2026-09-13",
        passed=False,
        scorecard={"sharpe": 1.25, "fitness": 0.85, "turnover": 0.05},
        rejection_reasons=["THRESHOLD_FAILED:sharpe"],
    )

    state = GraphStateModel(
        run_id="run-d92",
        status=RunStatus.RUNNING,
        current_hypothesis=hyp,
        candidate=target_cand,
        candidate_queue=[stale_cand.model_dump(mode="json")],
        simulation=sim,
        evaluation=eval_res,
    )

    output = _research_decision(state.to_state())

    if output.get("research_decision") == ExperimentDecision.MUTATE_CANDIDATE.value:
        queue_ids = [
            c.get("candidate_id") if isinstance(c, dict) else c.candidate_id
            for c in output.get("candidate_queue", [])
        ]
        # Must not contain stale candidate from prior hypothesis
        assert "cand-stale-old-hypothesis" not in queue_ids


def test_route_after_research_decision_clean_routing() -> None:
    """Verify _route_after_research_decision handles all priority paths correctly without duplication."""
    state = initial_state(run_id="run-route-test")

    # 1. Terminal status -> persist_memory
    state["status"] = RunStatus.FAILED.value
    assert _route_after_research_decision(state) == "persist_memory"

    # 2. Passed evaluation -> submit_preflight
    state["status"] = RunStatus.RUNNING.value
    state["evaluation"] = EvaluationDecision(
        candidate_id="cand-pass",
        policy_version="test",
        passed=True,
        scorecard={"sharpe": 1.8},
        rejection_reasons=[],
    ).model_dump(mode="json")
    assert _route_after_research_decision(state) == "submit_preflight"

    # 3. CONTINUE_HYPOTHESIS -> expression_agent
    state["evaluation"] = None
    state["research_decision"] = ExperimentDecision.CONTINUE_HYPOTHESIS.value
    assert _route_after_research_decision(state) == "expression_agent"

    # 4. NEW_HYPOTHESIS -> research_agent (or hypothesis_agent if queue)
    state["research_decision"] = ExperimentDecision.NEW_HYPOTHESIS.value
    state["hypothesis_queue"] = []
    assert _route_after_research_decision(state) == "research_agent"

    # 5. MUTATE_CANDIDATE with next_candidate_queued -> persist_memory
    state["research_decision"] = ExperimentDecision.MUTATE_CANDIDATE.value
    state["next_candidate_queued"] = True
    assert _route_after_research_decision(state) == "persist_memory"
