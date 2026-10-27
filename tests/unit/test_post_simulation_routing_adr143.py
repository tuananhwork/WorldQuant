"""Unit tests for ADR-143: Post-Simulation Batch Sync, Viability Parity, and Routing Integrity.

Verifies:
1. _dedupe clears candidate_queue when all batch candidates are duplicate.
2. _dedupe filters duplicate items out of candidate_queue on partial batch duplication.
3. _optimize_agent viability gate admits candidates routed by _route_after_research_decision (e.g. Sharpe >= 1.20 or PnL > 1M with low turnover).
4. _route_after_research_decision verifies eval_belongs_to_candidate on the passed branch before routing to optimize/submit.
5. _browser_simulate isolates individual request timeouts in a batch instead of crashing the entire batch.
6. _route_after_persist transitions to hypothesis_agent/research_agent when candidate is BLOCKED and queue is empty.
"""

from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock

from brain_research.application.contracts import BrowserOperationTimeoutError
from brain_research.domain.manager import ResearchBudget
from brain_research.domain.models import AlphaCandidate
from brain_research.domain.models_core import (
    CandidateStatus,
    ExecutionMode,
    ExternalOperationStatus,
    RunStatus,
)
from brain_research.domain.models_execution import (
    EvaluationDecision,
    SimulationRequest,
    SimulationResult,
)
from brain_research.domain.models_research import ResearchHypothesis
from brain_research.domain.run_state import GraphStateModel
from brain_research.graph.nodes.decision_promotion import _optimize_agent
from brain_research.graph.nodes.expression_nodes import _dedupe
from brain_research.graph.nodes.persistence_routes import (
    _route_after_persist,
    _route_after_research_decision,
)
from brain_research.graph.nodes.simulation_nodes import _browser_simulate


def test_dedupe_syncs_candidate_queue_when_batch_is_all_duplicate() -> None:
    """When all candidates in candidate_batch are duplicate, candidate_queue must be cleared."""
    c0 = AlphaCandidate(candidate_id="c0", expression="rank(close)", fingerprint="fp-0")
    c1 = AlphaCandidate(candidate_id="c1", expression="rank(open)", fingerprint="fp-1")
    c2 = AlphaCandidate(candidate_id="c2", expression="rank(vwap)", fingerprint="fp-2")

    state = GraphStateModel(
        run_id="run-1",
        candidate=c0,
        candidate_batch=[c0, c1, c2],
        candidate_queue=[c1, c2],
    )

    dedupe_fn = _dedupe(duplicate_check=lambda *args, **kwargs: True)
    res = dedupe_fn(state.model_dump(mode="json"))

    assert res.get("candidate_batch") == []
    assert res.get("candidate_queue") == [], (
        f"Expected candidate_queue to be cleared on full batch duplication, got {res.get('candidate_queue')}"
    )


def test_dedupe_syncs_candidate_queue_when_batch_has_partial_duplicates() -> None:
    """When some batch candidates are duplicate, they must also be removed from candidate_queue."""
    c0 = AlphaCandidate(candidate_id="c0", expression="rank(close)", fingerprint="fp-0")
    c1 = AlphaCandidate(candidate_id="c1", expression="rank(open)", fingerprint="fp-1")
    c2 = AlphaCandidate(candidate_id="c2", expression="rank(vwap)", fingerprint="fp-2")

    state = GraphStateModel(
        run_id="run-1",
        candidate=c0,
        candidate_batch=[c0, c1, c2],
        candidate_queue=[c1, c2],
    )

    # c1 is duplicate (fp-1), c0 and c2 are unique
    def mock_dup_check(run_id: str, fp: str, *args: Any, **kwargs: Any) -> bool:
        return fp == "fp-1"

    dedupe_fn = _dedupe(duplicate_check=mock_dup_check)
    res = dedupe_fn(state.model_dump(mode="json"))

    remaining_queue_ids = [
        item["candidate_id"] for item in (res.get("candidate_queue") or [])
    ]
    assert "c1" not in remaining_queue_ids, (
        f"Duplicate candidate c1 remained in candidate_queue: {remaining_queue_ids}"
    )
    assert remaining_queue_ids == ["c2"]


def test_optimize_agent_viability_gate_matches_router_conditions() -> None:
    """_optimize_agent must admit candidates that _route_after_research_decision routes to it."""
    cand = AlphaCandidate(
        candidate_id="c-near", expression="rank(close)", fingerprint="fp-near"
    )
    sim = SimulationResult(
        operation_key="op-near",
        candidate_id="c-near",
        execution_mode=ExecutionMode.SIMULATED,
        status=ExternalOperationStatus.SUCCEEDED,
        metrics={"sharpe": 1.22, "fitness": 0.80, "turnover": 0.25, "pnl": 800000.0},
    )
    eval_dec = EvaluationDecision(
        candidate_id="c-near",
        policy_version="v1",
        passed=False,
        scorecard={"sharpe": 1.22, "fitness": 0.80, "turnover": 0.25},
        rejection_reasons=["LOW_FITNESS"],
    )

    state = GraphStateModel(
        run_id="run-1",
        candidate=cand,
        simulation=sim,
        evaluation=eval_dec,
    )
    state_dict = state.model_dump(mode="json")

    # 1. Verify router sends this candidate to optimize_agent
    route = _route_after_research_decision(state_dict)
    assert route == "optimize_agent"

    # 2. Verify _optimize_agent actually invokes engine.optimize instead of returning early
    mock_browser = MagicMock()
    mock_engine = MagicMock()
    mock_opt_result = MagicMock()
    mock_opt_result.deadline_exceeded = False
    mock_opt_result.improved = False
    mock_opt_result.initial_score = 1.0
    mock_opt_result.best_score = 1.0
    mock_opt_result.initial_metrics = {"sharpe": 1.22}
    mock_opt_result.best_metrics = {"sharpe": 1.22}
    mock_opt_result.iterations_run = 1
    mock_opt_result.simulations_run = 2
    mock_opt_result.model_dump.return_value = {
        "candidate_id": "c-near",
        "improved": False,
    }
    mock_engine.optimize.return_value = mock_opt_result

    opt_node = _optimize_agent(browser=mock_browser, optimizer_engine=mock_engine)
    opt_res = opt_node(state_dict)

    assert mock_engine.optimize.called, (
        "Expected _optimize_agent to call engine.optimize for candidate routed by _route_after_research_decision"
    )
    assert opt_res.get("optimization_report") is not None


def test_route_after_research_decision_checks_eval_belongs_to_candidate_on_passed() -> (
    None
):
    """Stale passed evaluation from an old candidate must not route a new unevaluated candidate to optimize/submit."""
    new_cand = AlphaCandidate(
        candidate_id="cand-new", expression="rank(open)", fingerprint="fp-new"
    )
    stale_eval = EvaluationDecision(
        candidate_id="cand-old",
        policy_version="v1",
        passed=True,
        scorecard={"sharpe": 1.80, "fitness": 1.20},
        rejection_reasons=[],
    )

    state = GraphStateModel(
        run_id="run-1",
        candidate=new_cand,
        evaluation=stale_eval,
        next_candidate_queued=True,
    )

    route = _route_after_research_decision(state.model_dump(mode="json"))
    assert route not in ("optimize_agent", "submit_preflight"), (
        f"Stale evaluation from cand-old falsely routed cand-new to {route}"
    )
    assert route == "persist_memory"


def test_browser_simulate_isolates_timeout_in_batch() -> None:
    """When simulate_batch raises BrowserOperationTimeoutError, individual requests should be isolated so succeeded ones survive."""
    c0 = AlphaCandidate(candidate_id="c0", expression="rank(close)", fingerprint="fp-0")
    c1 = AlphaCandidate(candidate_id="c1", expression="rank(open)", fingerprint="fp-1")

    state = GraphStateModel(
        run_id="run-1",
        pipeline_v2_mode="shadow",
        candidate=c0,
        candidate_batch=[c0, c1],
        research_budget=ResearchBudget(max_total_experiments=10),
        current_hypothesis=ResearchHypothesis(hypothesis_id="hyp-1", statement="Test"),
    )

    mock_browser = MagicMock()
    mock_browser.simulate_batch.side_effect = BrowserOperationTimeoutError("op-c1")

    def mock_single_simulate(req: SimulationRequest) -> SimulationResult:
        if req.candidate_id == "c0":
            return SimulationResult(
                operation_key=req.operation_key,
                candidate_id="c0",
                execution_mode=ExecutionMode.SIMULATED,
                status=ExternalOperationStatus.SUCCEEDED,
                metrics={
                    "sharpe": 1.40,
                    "fitness": 1.10,
                    "turnover": 0.20,
                    "pnl": 2000000.0,
                },
            )
        raise BrowserOperationTimeoutError(req.operation_key)

    mock_browser.simulate.side_effect = mock_single_simulate

    sim_node = _browser_simulate(mock_browser)
    res = sim_node(state.model_dump(mode="json"))

    assert res.get("status") == RunStatus.RUNNING.value, (
        f"Expected run status RUNNING when at least one candidate in batch succeeded, got {res.get('status')}"
    )
    assert res.get("simulation", {}).get("candidate_id") == "c0"
    assert (
        res.get("simulation", {}).get("status")
        == ExternalOperationStatus.SUCCEEDED.value
    )


def test_route_after_persist_breaks_blocked_candidate_loop() -> None:
    """When candidate is BLOCKED and candidate_queue is empty, _route_after_persist must not loop back to expression_agent."""
    blocked_cand = AlphaCandidate(
        candidate_id="c-blocked",
        expression="rank(close)",
        fingerprint="fp-blocked",
        status=CandidateStatus.BLOCKED,
    )
    state = GraphStateModel(
        run_id="run-1",
        candidate=blocked_cand,
        candidate_queue=[],
        next_candidate_queued=False,
    )

    route = _route_after_persist(state.model_dump(mode="json"))
    assert route != "expression_agent", (
        "Blocked candidate with empty queue looped back to expression_agent instead of pivoting hypothesis/research"
    )
    assert route in ("hypothesis_agent", "research_agent")
