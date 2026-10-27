from __future__ import annotations

import json
from unittest.mock import MagicMock

from brain_research.agents.alpha_agent import AlphaAgent
from brain_research.domain.models import (
    AlphaCandidate,
    CandidateEvaluation,
    CandidateExperiment,
    CandidateSimulation,
)
from brain_research.domain.models_core import ExternalOperationStatus
from brain_research.domain.run_state import initial_state
from brain_research.graph.nodes.decision_nodes import _research_decision_impl
from brain_research.graph.nodes.evaluation_nodes import _evaluate
from brain_research.llm_contracts.strategist import (
    CandidateBatchDisposition,
    CandidateDispositionType,
    StrategicDecisionType,
    SynthesisReflectionDecision,
)


def test_reflect_and_decide_strategy_includes_entire_batch_in_prompt():
    mock_llm = MagicMock()
    mock_decision = SynthesisReflectionDecision(
        economic_diagnosis="Batch contains two high-conviction alphas and one noisy variant.",
        chosen_decision=StrategicDecisionType.PROMOTE,
        target_candidate_id="cand-batch-1",
        batch_dispositions=[
            CandidateBatchDisposition(
                candidate_id="cand-batch-1",
                disposition=CandidateDispositionType.PROMOTE,
            ),
            CandidateBatchDisposition(
                candidate_id="cand-batch-2",
                disposition=CandidateDispositionType.PROMOTE,
            ),
            CandidateBatchDisposition(
                candidate_id="cand-batch-3",
                disposition=CandidateDispositionType.DISCARD,
            ),
        ],
    )
    mock_llm.complete_json.return_value = mock_decision
    agent = AlphaAgent(client=mock_llm)

    cands = [
        AlphaCandidate(
            candidate_id=f"cand-batch-{i}",
            expression=f"rank(field_{i})",
            fingerprint=f"fp-batch-{i}",
            hypothesis_id="hyp-1",
        )
        for i in range(1, 4)
    ]
    sims = [
        CandidateSimulation(
            operation_key=f"op-batch-{i}",
            candidate_id=f"cand-batch-{i}",
            execution_mode="REAL",
            status=ExternalOperationStatus.SUCCEEDED,
            metrics={
                "sharpe": 1.69 if i == 1 else (1.55 if i == 2 else 0.85),
                "fitness": 1.26 if i == 1 else (1.15 if i == 2 else 0.40),
                "turnover": 0.06 if i < 3 else 0.45,
            },
        )
        for i in range(1, 4)
    ]

    decision = agent.reflect_and_decide_strategy(
        candidate=cands[0],
        candidate_batch=cands,
        simulation=sims[0],
        simulation_batch=sims,
        evaluation=CandidateEvaluation(
            candidate_id="cand-batch-1", policy_version="v1", passed=True
        ),
    )

    assert decision.chosen_decision == StrategicDecisionType.PROMOTE
    assert len(decision.batch_dispositions) == 3
    assert (
        decision.batch_dispositions[0].disposition == CandidateDispositionType.PROMOTE
    )
    assert (
        decision.batch_dispositions[1].disposition == CandidateDispositionType.PROMOTE
    )
    assert (
        decision.batch_dispositions[2].disposition == CandidateDispositionType.DISCARD
    )

    # Verify LLM received telemetry for all 3 candidates in batch
    call_args = mock_llm.complete_json.call_args
    user_prompt_str = call_args[1].get("user") or call_args[0][1]
    user_payload = json.loads(user_prompt_str)
    batch_candidates = user_payload.get("current_batch_candidates", [])
    assert len(batch_candidates) == 3
    assert {bc["candidate_id"] for bc in batch_candidates} == {
        "cand-batch-1",
        "cand-batch-2",
        "cand-batch-3",
    }


def test_decision_node_enqueues_all_promoted_candidates_from_batch():
    # When Strategist assigns PROMOTE to multiple candidates in a batch, both must be preserved
    mock_agent = MagicMock()
    mock_decision = SynthesisReflectionDecision(
        economic_diagnosis="Both cand-batch-1 and cand-batch-2 exceed optimal submission thresholds.",
        chosen_decision=StrategicDecisionType.PROMOTE,
        target_candidate_id="cand-batch-1",
        batch_dispositions=[
            CandidateBatchDisposition(
                candidate_id="cand-batch-1",
                disposition=CandidateDispositionType.PROMOTE,
            ),
            CandidateBatchDisposition(
                candidate_id="cand-batch-2",
                disposition=CandidateDispositionType.PROMOTE,
            ),
            CandidateBatchDisposition(
                candidate_id="cand-batch-3",
                disposition=CandidateDispositionType.DISCARD,
            ),
        ],
    )
    mock_agent.reflect_and_decide_strategy.return_value = mock_decision

    cands = [
        AlphaCandidate(
            candidate_id=f"cand-batch-{i}",
            expression=f"rank(field_{i})",
            fingerprint=f"fp-batch-{i}",
            hypothesis_id="hyp-1",
        )
        for i in range(1, 4)
    ]
    sims = [
        CandidateSimulation(
            operation_key=f"op-batch-{i}",
            candidate_id=f"cand-batch-{i}",
            execution_mode="REAL",
            status=ExternalOperationStatus.SUCCEEDED,
            metrics={"sharpe": 1.69 if i == 1 else (1.55 if i == 2 else 0.85)},
        )
        for i in range(1, 4)
    ]

    state = initial_state(
        run_id="run-test-batch-promote",
        iteration_id="iteration-1",
        candidate=cands[0],
        candidate_batch=cands,
    )
    state["simulation"] = sims[0].model_dump(mode="json")
    state["simulation_batch"] = [s.model_dump(mode="json") for s in sims]
    # Batch evaluation kept no current evaluation; passed members live in experiments.
    state["experiments"] = [
        CandidateExperiment(
            candidate=cands[i],
            simulation=sims[i],
            evaluation=CandidateEvaluation(
                candidate_id=cands[i].candidate_id,
                policy_version="v1",
                passed=i < 2,
            ),
        ).model_dump(mode="json")
        for i in range(3)
    ]

    output = _research_decision_impl(state, alpha_agent=mock_agent)

    # Primary promoted candidate is cand-batch-1 and its own evaluation travels with it
    assert output["research_decision"] == "PROMOTE"
    assert output["candidate_id"] == "cand-batch-1"
    assert output["evaluation"]["candidate_id"] == "cand-batch-1"

    # Additional promoted candidate (cand-batch-2) is preserved in candidate_queue for subsequent submission
    queue = output.get("candidate_queue", [])
    queue_ids = [q.get("candidate_id") for q in queue if isinstance(q, dict)]
    assert "cand-batch-2" in queue_ids
    # Discarded candidate (cand-batch-3) is NOT in the queue
    assert "cand-batch-3" not in queue_ids


def test_evaluate_node_preserves_batch_for_downstream_decision():
    # Verify that the evaluate node preserves candidate_batch and simulation_batch
    cands = [
        AlphaCandidate(
            candidate_id=f"cand-ev-{i}",
            expression="group_neutralize(ts_decay_linear(rank(close), 10), industry)",
            fingerprint=f"fp-ev-{i}",
            hypothesis_id="hyp-1",
        )
        for i in range(2)
    ]
    sims = [
        CandidateSimulation(
            operation_key=f"op-ev-{i}",
            candidate_id=f"cand-ev-{i}",
            execution_mode="REAL",
            status=ExternalOperationStatus.SUCCEEDED,
            metrics={"sharpe": 1.50 + i * 0.1, "fitness": 1.10, "turnover": 0.05},
        )
        for i in range(2)
    ]

    state = initial_state(
        run_id="run-test-ev-batch",
        iteration_id="iteration-1",
        candidate=cands[0],
        candidate_batch=cands,
    )
    state["simulation_batch"] = [s.model_dump(mode="json") for s in sims]
    from brain_research.domain.alpha import default_catalog

    state["catalog"] = default_catalog().model_dump(mode="json")

    res = _evaluate(state)

    # candidate_batch and simulation_batch must NOT be empty
    assert len(res["candidate_batch"]) == 2
    assert len(res["simulation_batch"]) == 2
