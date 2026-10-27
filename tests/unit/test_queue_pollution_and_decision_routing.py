"""Unit tests for Decision 92: eliminating candidate queue pollution on mutation and clean decision routing."""

from brain_research.domain.models import AlphaCandidate, ExperimentDecision
from brain_research.domain.models_core import (
    CandidateStatus,
    ExecutionMode,
    ExternalOperationStatus,
    RunStatus,
)
from brain_research.domain.models_execution import EvaluationDecision, SimulationResult
from brain_research.domain.models_research import ResearchHypothesis
from brain_research.domain.run_state import GraphStateModel, initial_state
from brain_research.graph.nodes.decision_nodes import _research_decision
from brain_research.graph.nodes.persistence_routes import _route_after_research_decision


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

    # 2. Passed evaluation -> optimize_agent (pre-opt) or robustness_agent (post-opt)
    state["status"] = RunStatus.RUNNING.value
    state["evaluation"] = EvaluationDecision(
        candidate_id="cand-pass",
        policy_version="test",
        passed=True,
        scorecard={"sharpe": 1.8},
        rejection_reasons=[],
    ).model_dump(mode="json")
    # Pre-optimization routes to optimize_agent (Decision 41/105)
    state["candidate"] = {
        "candidate_id": "cand-pass",
        "expression": "rank(close)",
        "fingerprint": "fp-pass",
    }
    assert _route_after_research_decision(state) == "optimize_agent"
    # Post-optimization routes to robustness (promotion is the only readiness producer)
    state["optimization_report"] = {
        "candidate_id": "cand-pass",
        "improved": True,
        "best_score": 1.9,
    }
    assert _route_after_research_decision(state) == "robustness_agent"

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


def test_manager_prioritizes_fresh_packet_over_old_active_hypotheses():
    from brain_research.application.manager import (
        ResearchBudget,
        ResearchManager,
    )
    from brain_research.domain.cartography import FactorCartography
    from brain_research.domain.manager import ResearchAction
    from brain_research.domain.memory import ResearchMemory
    from brain_research.domain.models import (
        AlphaCandidate,
        CandidateExperiment,
        ExperimentType,
    )
    from brain_research.domain.models_research import (
        ResearchGoal,
        ResearchHypothesis,
        ResearchPacket,
    )

    manager = ResearchManager(
        budget=ResearchBudget(max_total_experiments=50, max_hypotheses=10),
        memory=ResearchMemory(cartography=FactorCartography()),
    )
    goal = ResearchGoal(
        goal_id="goal-1",
        description="Test",
        target_universe="TOP3000",
        target_region="USA",
    )

    old_hyp = ResearchHypothesis(
        hypothesis_id="hyp-old",
        packet_id="pkt-old",
        goal_id="goal-1",
        title="Old Hyp",
        statement="Old Statement",
    )
    old_exp = CandidateExperiment(
        experiment_id="exp-1",
        hypothesis_id="hyp-old",
        experiment_type=ExperimentType.INITIAL_ALPHA,
        candidate=AlphaCandidate(
            candidate_id="c1", expression="close", fingerprint="fp1"
        ),
        metrics={"sharpe": 0.50},
    )

    from datetime import datetime, timezone

    from brain_research.domain.models_research import (
        ExpectedDirection,
        Horizon,
        HorizonUnit,
        ResearchClaim,
    )

    fresh_packet = ResearchPacket(
        packet_id="pkt-fresh-new",
        source_manifest=["synthetic://llm-research/pkt-fresh-new"],
        claims=[
            ResearchClaim(
                claim_id="clm-fresh-1",
                text="Fresh Economic Rationale",
                source_ids=["synthetic://llm-research/pkt-fresh-new"],
                as_of=datetime.now(timezone.utc),
                leakage_checked=True,
            )
        ],
        title="Fresh Research Anomaly",
        hypothesis="Fresh Research Hypothesis",
        mechanism="Fresh Mechanism",
        expected_direction=ExpectedDirection.POSITIVE,
        horizon=Horizon(value=10, unit=HorizonUnit.DAYS),
        target_categories=["Price Volume"],
        created_at=datetime.now(timezone.utc),
    )

    alloc = manager.allocate(
        goal=goal,
        hypotheses=[old_hyp],
        experiments=[old_exp],
        packet=fresh_packet,
    )

    assert alloc.action == ResearchAction.EXPLORE_NEW_HYPOTHESIS
    assert alloc.metadata.get("packet_id") == "pkt-fresh-new"
