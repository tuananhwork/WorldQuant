"""Unit tests verifying that strategist directional pivots flush stale candidate queue (ADR-209)."""

from __future__ import annotations

from unittest.mock import MagicMock

from brain_research.domain.evaluation_submission import EvaluationPolicy
from brain_research.domain.models import (
    AlphaCandidate,
    CandidateEvaluation,
    CandidateSimulation,
)
from brain_research.domain.models_core import CandidateStatus
from brain_research.graph.nodes.decision_nodes import _inner_research_decision_impl
from brain_research.llm_contracts.strategist import StrategicDecisionType
from brain_research.llm_contracts.strategist.schemas import (
    StrategicDirective,
    SynthesisReflectionDecision,
)


def test_orthogonal_pivot_flushes_stale_candidate_queue_and_respects_pivot() -> None:
    """When Strategist chooses ORTHOGONAL_PIVOT, it must NOT fall back to popping old candidates from queue."""
    target_cand = AlphaCandidate(
        candidate_id="cand-target-1",
        expression="multiply(rank(x), rank(y))",
        status=CandidateStatus.EVALUATED,
        fingerprint="fp-1",
    )
    stale_cand = AlphaCandidate(
        candidate_id="cand-stale-2",
        expression="add(rank(a), rank(b))",
        status=CandidateStatus.STATIC_VALID,
        fingerprint="fp-2",
    )
    reflection = SynthesisReflectionDecision(
        chosen_decision=StrategicDecisionType.ORTHOGONAL_PIVOT,
        economic_diagnosis="Concentrated weight violation from rank multiplication",
        target_candidate_id=target_cand.candidate_id,
        confidence_score=0.9,
        strategic_directives=[
            StrategicDirective(
                action="Pivot to orthogonal volatility factor",
                intended_improvement="Sharpe",
            )
        ],
        forbidden_motifs=[],
        suggested_operator_pool=["ts_decay_linear", "group_neutralize"],
        batch_dispositions=[],
        quarantined_concept_fields=[],
    )

    sim = CandidateSimulation(
        operation_key="op-1",
        candidate_id=target_cand.candidate_id,
        status="SUCCEEDED",
        execution_mode="REAL",
        metrics={"sharpe": 0.65, "pnl": 500000.0, "turnover": 0.25},
    )
    evaluation = CandidateEvaluation(
        candidate_id=target_cand.candidate_id,
        policy_version="test-v1",
        passed=False,
        rejection_reasons=["CONCENTRATED_WEIGHT"],
        scorecard={"sharpe": 0.65},
    )

    state = {
        "run_id": "run-test-123",
        "status": "RUNNING",
        "candidate": target_cand.model_dump(mode="json"),
        "candidate_id": target_cand.candidate_id,
        "candidate_queue": [stale_cand.model_dump(mode="json")],
        "candidate_batch": [],
        "simulation": sim.model_dump(mode="json"),
        "evaluation": evaluation.model_dump(mode="json"),
        "evaluation_policy": EvaluationPolicy(version="test-v1").model_dump(
            mode="json"
        ),
    }

    mock_agent = MagicMock()
    mock_agent.reflect_and_decide_strategy.return_value = reflection
    # Modeler returns no direct refinements, so decision node handles pivot routing
    mock_agent.refine_with_strategic_directive.return_value = []

    output = _inner_research_decision_impl(state, alpha_agent=mock_agent)

    # Decision must be ORTHOGONAL_PIVOT, NOT CONTINUE_HYPOTHESIS with stale candidate!
    assert output.get("research_decision") == "ORTHOGONAL_PIVOT"
    assert output.get("candidate_queue") == []
    assert output.get("next_candidate_queued") is False
