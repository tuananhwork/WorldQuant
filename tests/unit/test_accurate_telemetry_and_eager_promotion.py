from __future__ import annotations

import json
from unittest.mock import MagicMock

from brain_research.agents.alpha_agent import AlphaAgent
from brain_research.domain.manager import ResearchAction
from brain_research.domain.models import (
    AlphaCandidate,
    CandidateEvaluation,
    CandidateSimulation,
)
from brain_research.domain.models_core import ExternalOperationStatus
from brain_research.domain.run_state import initial_state
from brain_research.graph.nodes.decision_promotion import _robustness_agent
from brain_research.graph.nodes.persistence_routes import (
    _route_after_manager,
    _route_after_research_decision,
)
from brain_research.llm_contracts.strategist import (
    StrategicDecisionType,
    SynthesisReflectionDecision,
)


def test_passed_checks_never_formatted_as_failed_in_prompt():
    mock_llm = MagicMock()
    agent = AlphaAgent(client=mock_llm)

    # Candidate with high Sharpe 1.68, fitness 1.23, and ALL PASSING CHECKS
    cand = AlphaCandidate(
        candidate_id="cand-elite-1",
        expression="ts_decay_linear(rank(close), 10)",
        fingerprint="fp-elite-1",
        hypothesis_id="hyp-1",
    )
    all_passing_checks = [
        {"name": "LOW_SHARPE", "result": "PASS", "limit": 1.25, "value": 1.68},
        {"name": "LOW_FITNESS", "result": "PASS", "limit": 1.00, "value": 1.23},
        {"name": "LOW_TURNOVER", "result": "PASS", "limit": 0.01, "value": 0.0876},
        {"name": "HIGH_TURNOVER", "result": "PASS", "limit": 0.70, "value": 0.0876},
        {"name": "CONCENTRATED_WEIGHT", "result": "PASS"},
        {
            "name": "LOW_SUB_UNIVERSE_SHARPE",
            "result": "PASS",
            "limit": 0.74,
            "value": 1.41,
        },
        {"name": "MATCHES_COMPETITION", "result": "PASS"},
    ]
    sim = CandidateSimulation(
        operation_key="op-elite-1",
        candidate_id="cand-elite-1",
        execution_mode="REAL",
        status=ExternalOperationStatus.SUCCEEDED,
        metrics={"sharpe": 1.68, "fitness": 1.23, "turnover": 0.0876, "pnl": 3200000.0},
        checks=all_passing_checks,
    )
    evaluation = CandidateEvaluation(
        candidate_id="cand-elite-1",
        policy_version="v1",
        passed=True,
        rejection_reasons=[],
    )

    sys_p, user_p = agent._build_refinement_prompt(
        candidate=cand,
        simulation=sim,
        evaluation=evaluation,
        failed_checks=all_passing_checks,  # Passed in raw checks list
    )

    user_payload = json.loads(user_p)
    failed_checks_in_prompt = user_payload.get("failed_checks_and_cues", [])
    # Zero failing checks must be present!
    assert len(failed_checks_in_prompt) == 0
    assert not any("LOW_SHARPE" in str(item) for item in failed_checks_in_prompt)
    assert not any("LOW_FITNESS" in str(item) for item in failed_checks_in_prompt)


def test_reflect_and_decide_strategy_injects_promotion_guidance_when_checks_pass():
    mock_llm = MagicMock()
    mock_decision = SynthesisReflectionDecision(
        economic_diagnosis="High conviction alpha with Sharpe 1.69 and Fitness 1.26.",
        chosen_decision=StrategicDecisionType.PROMOTE,
        confidence_score=0.95,
    )
    mock_llm.complete_json.return_value = mock_decision
    agent = AlphaAgent(client=mock_llm)

    cand = AlphaCandidate(
        candidate_id="cand-elite-2",
        expression="ts_decay_linear(rank(close), 10)",
        fingerprint="fp-elite-2",
        hypothesis_id="hyp-1",
    )
    all_passing_checks = [
        {"name": "LOW_SHARPE", "result": "PASS", "limit": 1.25, "value": 1.69},
        {"name": "LOW_FITNESS", "result": "PASS", "limit": 1.00, "value": 1.26},
        {"name": "CONCENTRATED_WEIGHT", "result": "PASS"},
    ]
    sim = CandidateSimulation(
        operation_key="op-elite-2",
        candidate_id="cand-elite-2",
        execution_mode="REAL",
        status=ExternalOperationStatus.SUCCEEDED,
        metrics={"sharpe": 1.69, "fitness": 1.26, "turnover": 0.063, "pnl": 3400000.0},
        checks=all_passing_checks,
    )
    evaluation = CandidateEvaluation(
        candidate_id="cand-elite-2",
        policy_version="v1",
        passed=True,
        rejection_reasons=[],
    )

    decision = agent.reflect_and_decide_strategy(
        candidate=cand,
        simulation=sim,
        evaluation=evaluation,
        failed_checks=all_passing_checks,
    )
    assert decision.chosen_decision == StrategicDecisionType.PROMOTE

    # Verify user payload sent to LLM contains promotion guidance
    call_args = mock_llm.complete_json.call_args
    user_prompt_str = call_args[1].get("user") or call_args[0][1]
    user_payload = json.loads(user_prompt_str)
    assert user_payload.get("all_policy_checks_passed") is True
    assert "PROMOTE" in user_payload.get("promotion_guidance", "")
    assert len(user_payload.get("failed_checks_and_cues", [])) == 0


def test_robustness_agent_null_safety_when_candidate_is_none():
    # When candidate is None, _robustness_agent should not raise AttributeError
    mock_browser = MagicMock()
    rob_node = _robustness_agent(browser=mock_browser)

    state = initial_state(
        run_id="run-test-null",
        iteration_id="iteration-16",
    )
    state["candidate"] = None

    # Calling robustness node on None candidate must return gracefully with ROBUSTNESS_SKIPPED
    res_state = rob_node(state)
    assert res_state["status"] == "RUNNING"
    events = res_state.get("audit_events", [])
    assert any(
        (
            ev.get("event_type")
            if isinstance(ev, dict)
            else getattr(ev, "event_type", None)
        )
        == "ROBUSTNESS_SKIPPED"
        for ev in events
    )


def test_route_after_manager_null_safety():
    # When research_allocation has RUN_ROBUSTNESS but candidate is None -> route to hypothesis_agent
    state = initial_state(
        run_id="run-test-null",
        iteration_id="iteration-16",
    )
    state["candidate"] = None
    state["research_allocation"] = {
        "action": ResearchAction.RUN_ROBUSTNESS.value,
        "priority": 9,
    }

    target = _route_after_manager(state)
    assert target == "hypothesis_agent"


def test_route_after_research_decision_routes_promote_to_preflight():
    cand = AlphaCandidate(
        candidate_id="cand-test-promote",
        expression="rank(close)",
        fingerprint="fp-test-promote",
        hypothesis_id="hyp-1",
    )
    evaluation = CandidateEvaluation(
        candidate_id="cand-test-promote",
        policy_version="v1",
        passed=True,
    )
    state = initial_state(
        run_id="run-test-promote",
        iteration_id="iteration-1",
        candidate=cand,
    )
    state["research_decision"] = "PROMOTE"
    state["evaluation"] = evaluation.model_dump(mode="json")

    target = _route_after_research_decision(state)
    assert target == "optimize_agent"
