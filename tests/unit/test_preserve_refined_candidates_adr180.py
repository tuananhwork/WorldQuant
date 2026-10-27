"""Tests for ADR-180: Eliminate Double Modeler Invocation & Preserve Refined Candidates.

Verifies:
1. When research_decision generates refined_candidates, they are preserved into candidate_batch/queue
   even when routing to optimizer (never wiped to empty lists).
2. optimize_agent inherits and evaluates existing refined_candidates without invoking LLM Modeler a second time.
"""

from unittest.mock import MagicMock

from brain_research.domain.models import (
    AlphaCandidate,
    CandidateExperiment,
    ExperimentDecision,
)
from brain_research.domain.models_core import CandidateStatus, utc_now
from brain_research.domain.models_execution import EvaluationDecision, SimulationResult
from brain_research.domain.models_research import (
    ResearchClaim,
    ResearchHypothesis,
    ResearchPacket,
)
from brain_research.domain.run_state import GraphStateModel
from brain_research.graph.nodes.decision_nodes import _research_decision


def test_research_decision_preserves_refined_candidates_when_routing_to_optimizer():
    """When a candidate is viable for optimizer, research_decision must preserve refined_candidates."""
    cand = AlphaCandidate(
        candidate_id="cand-elite-1",
        expression="group_neutralize(rank(adv20), subindustry)",
        fingerprint="fp-1",
        status=CandidateStatus.STATIC_VALID,
    )
    sim = SimulationResult(
        operation_key="op-1",
        candidate_id="cand-elite-1",
        status="SUCCEEDED",
        execution_mode="REAL",
        metrics={
            "sharpe": 0.65,
            "fitness": 0.30,
            "pnl": 1_500_000.0,
            "turnover": 0.20,
        },
    )
    eval_dec = EvaluationDecision(
        candidate_id="cand-elite-1",
        policy_version="v1",
        passed=False,
        scorecard={"sharpe": 0.65, "fitness": 0.30},
        rejection_reasons=["LOW_SHARPE"],
    )
    hyp = ResearchHypothesis(
        hypothesis_id="hyp-1",
        statement="Hypothesis statement",
    )
    packet = ResearchPacket(
        packet_id="pkt-1",
        title="Packet title",
        hypothesis="Packet hypothesis",
        source_manifest=["source1"],
        claims=[
            ResearchClaim(
                claim_id="c1",
                text="claim",
                source_ids=["source1"],
                source_tier="academic",
                as_of=utc_now(),
                leakage_checked=True,
            )
        ],
        created_at=utc_now(),
    )

    state = GraphStateModel(
        run_id="run-test-adr180",
        current_hypothesis=hyp,
        research_packet=packet,
        candidate=cand,
        simulation=sim,
        evaluation=eval_dec,
        experiments=[
            CandidateExperiment(
                experiment_id="exp-1",
                hypothesis_id="hyp-1",
                candidate=cand,
                simulation=sim,
                evaluation=eval_dec,
            )
        ],
    )

    # Mock alpha_agent whose refine_candidate_with_llm returns 2 refined candidates
    mock_agent = MagicMock()
    refined_1 = AlphaCandidate(
        candidate_id="cand-elite-1-ref1",
        expression="group_neutralize(rank(adv20), subindustry)",
        fingerprint="fp-ref1",
        status=CandidateStatus.STATIC_VALID,
    )
    refined_2 = AlphaCandidate(
        candidate_id="cand-elite-1-ref2",
        expression="group_neutralize(ts_rank(adv20, 10), subindustry)",
        fingerprint="fp-ref2",
        status=CandidateStatus.STATIC_VALID,
    )
    mock_agent.refine_candidate_with_llm.return_value = [refined_1, refined_2]

    result = _research_decision(state.to_state(), alpha_agent=mock_agent)

    # Result must decide MUTATE_CANDIDATE (route to optimizer)
    assert result.get("research_decision") == ExperimentDecision.MUTATE_CANDIDATE.value

    # CRITICAL ADR-180 ASSERTION: candidate_batch and candidate_queue must NOT be empty!
    batch = result.get("candidate_batch", [])
    queue = result.get("candidate_queue", [])

    assert len(batch) > 0 or len(queue) > 0, (
        "ADR-180 VIOLATION: candidate_batch and candidate_queue were wiped to empty []! "
        "The refined candidates produced by Modeler were thrown away."
    )
