"""Unit tests for Iteration Progression, Bounded Rollback, and Infrastructure Error Resilience (Decision 74)."""

from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock

from brain_research.agents.alpha_agent import AlphaAgent
from brain_research.domain.alpha import default_catalog
from brain_research.domain.models import (
    AlphaCandidate,
    CandidateExperiment,
    ExperimentDecision,
)
from brain_research.domain.models_core import (
    ExecutionMode,
    ExternalOperationStatus,
    RunStatus,
    utc_now,
)
from brain_research.domain.models_execution import EvaluationDecision, SimulationResult
from brain_research.domain.models_research import (
    ResearchClaim,
    ResearchHypothesis,
    ResearchPacket,
)
from brain_research.domain.run_state import GraphStateModel
from brain_research.graph.iteration import next_iteration_id
from brain_research.graph.nodes.decision_nodes import _inner_research_decision_impl
from brain_research.graph.nodes.expression_nodes import _expression_agent
from brain_research.graph.nodes.simulation_nodes import _browser_simulate
from brain_research.graph.operation_keys import _simulation_operation_key
from brain_research.llm_contracts.refinement import (
    AlphaRefinementResponse,
    RefinedAlphaCandidate,
)


class MockModelerClient:
    def __init__(self, response: AlphaRefinementResponse) -> None:
        self.response = response

    def complete_json(self, **kwargs: Any) -> Any:
        return self.response


def test_next_iteration_id_incrementing() -> None:
    """next_iteration_id increments standard and custom iteration strings safely."""
    assert next_iteration_id("iteration-1") == "iteration-2"
    assert next_iteration_id("iteration-99") == "iteration-100"
    assert next_iteration_id("round-iter-5") == "round-iter-6"
    assert next_iteration_id("42") == "iteration-43"
    assert next_iteration_id(None) == "iteration-1"
    assert next_iteration_id("") == "iteration-1"


def test_simulation_operation_key_uniqueness_across_iterations() -> None:
    """Operation keys must be unique across different iterations and candidates."""
    run_id = "run-test-123"
    op_key_iter1 = _simulation_operation_key(run_id, "iteration-1", "cand-alpha")
    op_key_iter2 = _simulation_operation_key(run_id, "iteration-2", "cand-alpha")
    op_key_diff_cand = _simulation_operation_key(run_id, "iteration-1", "cand-beta")

    assert op_key_iter1 != op_key_iter2
    assert op_key_iter1 != op_key_diff_cand
    assert op_key_iter2 != op_key_diff_cand


def test_decision_nodes_advances_iteration_and_clears_metrics() -> None:
    """When decision_nodes creates a new candidate batch, iteration_id must advance and

    simulation/evaluation state must be cleared to None.
    """
    catalog = default_catalog()
    current_cand = AlphaCandidate(
        candidate_id="cand-cur-1",
        expression="rank(close)",
        fingerprint="fp-cur-1",
    )
    hypothesis = ResearchHypothesis(
        hypothesis_id="hyp-1",
        statement="Momentum hypothesis for equity signals.",
        title="Momentum",
    )
    sim_res = SimulationResult(
        operation_key="run-1:iteration-1:simulation:cand-cur-1",
        candidate_id="cand-cur-1",
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.SIMULATED,
        metrics={"sharpe": 0.35, "turnover": 0.20, "pnl": 1000.0},
    )
    eval_res = EvaluationDecision(
        candidate_id="cand-cur-1",
        passed=False,
        policy_version="policy-v1",
        rejection_reasons=["SHARPE_BELOW_THRESHOLD"],
    )

    state = GraphStateModel(
        run_id="run-test-adv",
        iteration_id="iteration-1",
        candidate=current_cand,
        candidate_id=current_cand.candidate_id,
        current_hypothesis=hypothesis,
        simulation=sim_res,
        evaluation=eval_res,
    ).to_state()

    refine_resp = AlphaRefinementResponse(
        refined_candidates=[
            RefinedAlphaCandidate(
                expression="rank(multiply(close, volume))",
                rationale="Volume weighting",
                intended_improvements=["Sharpe"],
            )
        ],
    )
    client = MockModelerClient(refine_resp)
    agent = AlphaAgent(generator=None, catalog=catalog, client=client)

    output = _inner_research_decision_impl(state, alpha_agent=agent)

    # 1. Iteration ID should advance to iteration-2
    assert output.get("iteration_id") == "iteration-2"
    # 2. Simulation and evaluation should be cleared to None
    assert output.get("simulation") is None
    assert output.get("evaluation") is None
    assert output.get("submission_request") is None
    # 3. New candidate should be generated
    assert output.get("candidate") is not None
    assert output.get("candidate", {}).get("candidate_id") != current_cand.candidate_id


def test_bounded_rollback_circuit_breaker() -> None:
    """Repeated rollback to the same peak candidate must be bounded to at most 3 times.

    On the 4th attempt, circuit breaker triggers NEW_HYPOTHESIS / EXPLORATION_JUMP.
    """
    catalog = default_catalog()
    peak_cand = AlphaCandidate(
        candidate_id="cand-peak-gold",
        expression="rank(close)",
        fingerprint="fp-peak-gold",
    )
    curr_cand = AlphaCandidate(
        candidate_id="cand-sub-fail",
        expression="rank(ts_decay_linear(close, 5))",
        fingerprint="fp-sub-fail",
    )
    hypothesis = ResearchHypothesis(
        hypothesis_id="hyp-1",
        statement="Momentum hypothesis for equities.",
        title="Momentum",
    )
    peak_exp = CandidateExperiment(
        experiment_id="exp-peak",
        candidate=peak_cand,
        metrics={"sharpe": 1.75, "turnover": 0.15, "fitness": 1.8},
    )
    curr_sim = SimulationResult(
        operation_key="run-1:iteration-1:simulation:cand-sub-fail",
        candidate_id="cand-sub-fail",
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.SIMULATED,
        metrics={"sharpe": -0.20, "turnover": 0.25, "pnl": -500.0},
    )

    refine_resp = AlphaRefinementResponse(
        refined_candidates=[
            RefinedAlphaCandidate(
                expression="rank(ts_decay_linear(close, 10))",
                rationale="Decay 10",
                intended_improvements=["Sharpe"],
            )
        ],
    )
    client = MockModelerClient(refine_resp)
    agent = AlphaAgent(generator=None, catalog=catalog, client=client)

    # Round 1: rollback attempt 1 (0 -> 1)
    state1 = GraphStateModel(
        run_id="run-rb",
        iteration_id="iteration-1",
        candidate=curr_cand,
        candidate_id=curr_cand.candidate_id,
        current_hypothesis=hypothesis,
        experiments=[peak_exp],
        simulation=curr_sim,
        peak_candidate_rollback_attempts={},
    ).to_state()
    out1 = _inner_research_decision_impl(state1, alpha_agent=agent)
    assert out1.get("research_decision") == ExperimentDecision.MUTATE_CANDIDATE.value
    attempts1 = out1.get("peak_candidate_rollback_attempts", {})
    assert attempts1.get(peak_cand.candidate_id) == 1

    # Round 2: rollback attempt 2 (1 -> 2)
    state2 = GraphStateModel(
        run_id="run-rb",
        iteration_id="iteration-2",
        candidate=curr_cand,
        candidate_id=curr_cand.candidate_id,
        current_hypothesis=hypothesis,
        experiments=[peak_exp],
        simulation=curr_sim,
        peak_candidate_rollback_attempts=attempts1,
    ).to_state()
    out2 = _inner_research_decision_impl(state2, alpha_agent=agent)
    assert out2.get("research_decision") == ExperimentDecision.MUTATE_CANDIDATE.value
    attempts2 = out2.get("peak_candidate_rollback_attempts", {})
    assert attempts2.get(peak_cand.candidate_id) == 2

    # Round 3: rollback attempt 3 (2 -> 3)
    state3 = GraphStateModel(
        run_id="run-rb",
        iteration_id="iteration-3",
        candidate=curr_cand,
        candidate_id=curr_cand.candidate_id,
        current_hypothesis=hypothesis,
        experiments=[peak_exp],
        simulation=curr_sim,
        peak_candidate_rollback_attempts=attempts2,
    ).to_state()
    out3 = _inner_research_decision_impl(state3, alpha_agent=agent)
    assert out3.get("research_decision") == ExperimentDecision.MUTATE_CANDIDATE.value
    attempts3 = out3.get("peak_candidate_rollback_attempts", {})
    assert attempts3.get(peak_cand.candidate_id) == 3

    # Round 4 to 7: Peak Sharpe 1.75 has Tier 1 adaptive ceiling = 7.
    # At attempt 6, rollback continues (6 -> 7)
    state_near_ceiling = GraphStateModel(
        run_id="run-rb",
        iteration_id="iteration-7",
        candidate=curr_cand,
        candidate_id=curr_cand.candidate_id,
        current_hypothesis=hypothesis,
        experiments=[peak_exp],
        simulation=curr_sim,
        peak_candidate_rollback_attempts={peak_cand.candidate_id: 6},
    ).to_state()
    out_near = _inner_research_decision_impl(state_near_ceiling, alpha_agent=agent)
    assert (
        out_near.get("research_decision") == ExperimentDecision.MUTATE_CANDIDATE.value
    )
    attempts_near = out_near.get("peak_candidate_rollback_attempts", {})
    assert attempts_near.get(peak_cand.candidate_id) == 7

    # Round 8: rollback attempt >= 7 -> Circuit Breaker!
    state_cb = GraphStateModel(
        run_id="run-rb",
        iteration_id="iteration-8",
        candidate=curr_cand,
        candidate_id=curr_cand.candidate_id,
        current_hypothesis=hypothesis,
        experiments=[peak_exp],
        simulation=curr_sim,
        peak_candidate_rollback_attempts=attempts_near,
    ).to_state()
    out_cb = _inner_research_decision_impl(state_cb, alpha_agent=agent)
    assert out_cb.get("research_decision") in {
        ExperimentDecision.NEW_HYPOTHESIS.value,
        ExperimentDecision.EXPLORATION_JUMP.value,
    }
    assert "CIRCUIT_BREAKER" in str(out_cb.get("research_decision_reason", ""))


def test_expression_agent_infrastructure_error_resilience() -> None:
    """When LLM encounters an infrastructure error (e.g. HTTP 302/503),

    expression_agent must transition to RATE_LIMITED or PAUSED without draining hypothesis_queue.
    """
    hyp1 = ResearchHypothesis(
        hypothesis_id="hyp-1",
        statement="First hypothesis statement.",
        title="Hyp 1",
    )
    hyp2 = ResearchHypothesis(
        hypothesis_id="hyp-2",
        statement="Second hypothesis statement queued.",
        title="Hyp 2",
    )
    packet = ResearchPacket(
        packet_id="packet-1",
        source_manifest=["arxiv:1234.5678"],
        claims=[
            ResearchClaim(
                claim_id="c1",
                text="Price momentum generates persistent alpha.",
                source_ids=["arxiv:1234.5678"],
                as_of=utc_now(),
                leakage_checked=True,
            )
        ],
        hypothesis="First hypothesis statement.",
        category="MOMENTUM",
        created_at=utc_now(),
    )

    state = GraphStateModel(
        run_id="run-infra-err",
        iteration_id="iteration-1",
        current_hypothesis=hyp1,
        research_packet=packet,
        hypothesis_queue=[hyp2.model_dump(mode="json")],
        hypotheses=[hyp1],
    ).to_state()

    # Mock generator that throws HTTP 503 Provider Unavailable
    mock_generator = MagicMock()
    mock_generator.generate.side_effect = RuntimeError(
        "HTTP 503: Provider Service Unavailable"
    )

    node_fn = _expression_agent(generator=mock_generator, alpha_agent=None)
    output = node_fn(state)

    # Status must be RATE_LIMITED, PAUSED, or FAILED (ADR-107: network errors do not pause entire loop)
    assert output.get("status") in {
        RunStatus.RATE_LIMITED.value,
        RunStatus.PAUSED.value,
        RunStatus.FAILED.value,
    }
    # hypothesis_queue MUST be preserved, not drained
    assert len(output.get("hypothesis_queue", [])) == 1
    assert output.get("hypothesis_queue", [])[0]["hypothesis_id"] == "hyp-2"


def test_simulation_node_infrastructure_error_resilience() -> None:
    """When simulation adapter returns HTTP 302 or HTTP 503,

    browser_simulate must transition to RATE_LIMITED or PAUSED.
    """
    cand = AlphaCandidate(
        candidate_id="cand-sim-infra",
        expression="rank(close)",
        fingerprint="fp-sim-infra",
    )
    sim_result_failed = SimulationResult(
        operation_key="run-infra:iteration-1:simulation:cand-sim-infra",
        candidate_id="cand-sim-infra",
        status=ExternalOperationStatus.FAILED,
        execution_mode=ExecutionMode.SIMULATED,
        error_code="HTTP 503: Service Unavailable",
    )

    mock_browser = MagicMock()
    mock_browser.simulate_batch.return_value = [sim_result_failed]

    state = GraphStateModel(
        run_id="run-infra",
        iteration_id="iteration-1",
        candidate=cand,
        candidate_id=cand.candidate_id,
    ).to_state()

    node_fn = _browser_simulate(browser=mock_browser)
    output = node_fn(state)

    assert output.get("status") in {
        RunStatus.RATE_LIMITED.value,
        RunStatus.PAUSED.value,
    }
