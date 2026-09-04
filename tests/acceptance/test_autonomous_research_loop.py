"""Acceptance test verifying autonomous research opportunity loop."""

from __future__ import annotations

from datetime import datetime, timezone

from langgraph.checkpoint.memory import MemorySaver

from brain_research.adapters.browser import FixtureBrowserAdapter
from brain_research.domain.alpha import default_catalog
from brain_research.domain.memory import ResearchMemory
from brain_research.domain.models import (
    AlphaCandidate,
    CandidateExperiment,
    EvaluationDecision,
    ExperimentDecision,
    HypothesisStatus,
    PolicySnapshot,
    ResearchClaim,
    ResearchHypothesis,
    ResearchPacket,
    RunStatus,
    SimulationResult,
    SubmissionRecord,
)
from brain_research.graph.autonomous import build_autonomous_workflow
from brain_research.graph.state import initial_state


def _sample_packet() -> ResearchPacket:
    return ResearchPacket(
        packet_id="packet-acceptance-1",
        source_manifest=["source-1"],
        created_at=datetime.now(timezone.utc),
        claims=[
            ResearchClaim(
                claim_id="claim-1",
                text="Fundamental valuation yield anomalies generate steady alpha.",
                source_ids=["source-1"],
                as_of=datetime.now(timezone.utc),
                leakage_checked=True,
            )
        ],
        hypothesis="Cross-sectional valuation yield anomalies generate steady alpha.",
        formula_patterns=["group_rank", "rank"],
    )


def test_autonomous_opportunity_discovery_and_hypothesis_formulation(
    successful_simulation: SimulationResult,
    successful_submission: SubmissionRecord,
) -> None:
    """Verify graph discovers opportunities and formulates hypothesis."""
    catalog = default_catalog()
    browser = FixtureBrowserAdapter(
        simulation_result=successful_simulation,
        submit_result=successful_submission,
    )
    checkpointer = MemorySaver()
    packet = _sample_packet()

    policy = PolicySnapshot(
        version="test-policy",
        autonomous_submit_enabled=True,
        submit_contract_verified=True,
        browser_automation_enabled=True,
    )

    app = build_autonomous_workflow(
        browser=browser,
        checkpointer=checkpointer,
        catalog=catalog,
        seed_packet=packet,
    )

    state = initial_state(
        run_id="run-opp-discovery-1",
        iteration_id="iter-1",
        policy=policy,
        candidate=AlphaCandidate(
            candidate_id="cand-1",
            expression="group_rank(pe, subindustry)",
            fingerprint="fp-cand-1",
        ),
        workflow_mode="autonomous",
    )

    thread = {"configurable": {"thread_id": "test-thread-opp-disc"}}
    result = app.invoke(state, config=thread)

    assert result["status"] == RunStatus.COMPLETED.value
    assert "research_packet" in result
    assert "current_hypothesis" in result
    # The packet lacks a complete falsifiable contract, so hypotheses remain
    # exploration-only until explicit contract metadata is supplied.
    assert result["current_hypothesis"]["status"] == "EXPLORATION_ONLY"
    assert "research_memory" in result
    assert len(result["audit_events"]) > 0


def test_autonomous_opportunity_transition_on_exhaustion(
    successful_simulation: SimulationResult,
    successful_submission: SubmissionRecord,
) -> None:
    """Verify Manager transitions to orthogonal opportunity on exhaustion."""
    catalog = default_catalog()
    browser = FixtureBrowserAdapter(
        simulation_result=successful_simulation,
        submit_result=successful_submission,
    )
    checkpointer = MemorySaver()
    packet = _sample_packet()

    # Pre-populate memory with failed price experiments
    memory = ResearchMemory()
    for i in range(4):
        exp = CandidateExperiment(
            experiment_id=f"exp-price-{i}",
            hypothesis_id="hyp-price-old",
            candidate=AlphaCandidate(
                candidate_id=f"cand-price-{i}",
                expression=f"rank(close) + {i}",
                fingerprint=f"fp-{i}",
            ),
            metrics={"sharpe": 0.40, "turnover": 1.20},
            evaluation=EvaluationDecision(
                candidate_id=f"cand-price-{i}",
                policy_version="test-policy",
                passed=False,
                rejection_reasons=["HIGH_TURNOVER", "LOW_SHARPE"],
            ),
            rejection_reasons=["HIGH_TURNOVER", "LOW_SHARPE"],
        )
        memory.add_experiment(exp)

    policy = PolicySnapshot(
        version="test-policy",
        autonomous_submit_enabled=True,
        submit_contract_verified=True,
        browser_automation_enabled=True,
    )

    app = build_autonomous_workflow(
        browser=browser,
        checkpointer=checkpointer,
        catalog=catalog,
        seed_packet=packet,
    )

    state = initial_state(
        run_id="run-transition-1",
        iteration_id="iter-transition-1",
        policy=policy,
        candidate=AlphaCandidate(
            candidate_id="cand-trans-1",
            expression="group_rank(pe, subindustry)",
            fingerprint="fp-trans-1",
        ),
        workflow_mode="autonomous",
    )
    state["research_memory"] = memory.model_dump(mode="json")
    state["research_decision"] = ExperimentDecision.NEW_HYPOTHESIS.value
    state["current_hypothesis"] = ResearchHypothesis(
        hypothesis_id="hyp-price-old",
        goal_id="goal-run-transition-1",
        statement="Failed old price hypothesis",
        status=HypothesisStatus.ABANDONED,
    ).model_dump(mode="json")

    thread = {"configurable": {"thread_id": "test-thread-transition"}}
    result = app.invoke(state, config=thread)

    assert result["status"] == RunStatus.COMPLETED.value
    # Assert manager allocated EXPLORE_NEW_HYPOTHESIS
    assert result["research_allocation"]["action"] == "EXPLORE_NEW_HYPOTHESIS"
    # Assert newly formulated hypothesis is not the old abandoned one
    assert result["current_hypothesis"]["hypothesis_id"] != "hyp-price-old"
    # The packet lacks a complete falsifiable contract, so hypotheses remain
    # exploration-only until explicit contract metadata is supplied.
    assert result["current_hypothesis"]["status"] == "EXPLORATION_ONLY"
    assert "autonomous_opportunity" in result["current_hypothesis"]["tags"]
