"""Unit tests for persistence nodes: routing precedence, terminal statuses, and hypothesis change priority."""

from __future__ import annotations

from langgraph.graph import END

from brain_research.domain.models import AlphaCandidate, ExperimentDecision
from brain_research.domain.models_core import RunStatus
from brain_research.domain.run_state import GraphStateModel
from brain_research.graph.nodes.persistence_nodes import _route_after_simulation
from brain_research.graph.nodes.persistence_routes import _route_after_persist


def _dummy_candidate(
    candidate_id: str = "cand-test", expression: str = "rank(close)"
) -> AlphaCandidate:
    return AlphaCandidate(
        candidate_id=candidate_id,
        expression=expression,
        fingerprint=f"fp-{candidate_id}",
    )


# =========================================================================
# 1. TERMINAL STATUS PRECEDENCE TESTS: PAUSED, BLOCKED, FAILED -> END
# =========================================================================


def test_route_after_persist_routes_paused_immediately_to_end() -> None:
    """PAUSED status must immediately route to END regardless of queues or decisions."""
    cand = _dummy_candidate()
    queued = _dummy_candidate("cand-q")
    state = GraphStateModel(
        run_id="run-paused-persist",
        status=RunStatus.PAUSED,
        candidate=cand,
        candidate_queue=[queued],
        next_candidate_queued=True,
        research_decision=ExperimentDecision.CONTINUE_HYPOTHESIS,
    ).to_state()

    assert _route_after_persist(state) == END


def test_route_after_persist_routes_all_terminal_statuses_to_end() -> None:
    """All terminal operational statuses immediately terminate graph execution at END."""
    cand = _dummy_candidate()
    terminal_statuses = [
        RunStatus.PAUSED,
        RunStatus.BLOCKED,
        RunStatus.FAILED,
        RunStatus.NEEDS_REVIEW,
        RunStatus.RATE_LIMITED,
        RunStatus.AUTH_REQUIRED,
        RunStatus.UNKNOWN_EXTERNAL_RESULT,
        RunStatus.COMPLETED,
        RunStatus.COMPLETED_WITHOUT_SUBMISSION,
    ]
    for st in terminal_statuses:
        state = GraphStateModel(
            run_id=f"run-{st.value}",
            status=st,
            candidate=cand,
            next_candidate_queued=True,
            candidate_queue=[_dummy_candidate("q")],
        ).to_state()
        assert _route_after_persist(state) == END


def test_route_after_simulation_routes_paused_to_persist_memory() -> None:
    """Simulation router routes PAUSED directly to persist_memory."""
    cand = _dummy_candidate()
    state = GraphStateModel(
        run_id="run-paused-sim",
        status=RunStatus.PAUSED,
        candidate=cand,
    ).to_state()

    assert _route_after_simulation(state) == "persist_memory"


# =========================================================================
# 2. HYPOTHESIS DIVERSIFICATION PRIORITY OVER QUEUE
# =========================================================================


def test_new_hypothesis_precedes_non_empty_candidate_queue() -> None:
    """When decision is NEW_HYPOTHESIS, route to research/hypothesis agent even if queue is populated."""
    cand = _dummy_candidate("cand-old")
    queued = _dummy_candidate("cand-stale")

    state = GraphStateModel(
        run_id="run-new-hyp-queue",
        status=RunStatus.RUNNING,
        candidate=cand,
        candidate_queue=[queued],
        next_candidate_queued=True,
        research_decision=ExperimentDecision.NEW_HYPOTHESIS,
    ).to_state()

    route = _route_after_persist(state)
    # Must NOT route to static_validate! Must route to research_agent or hypothesis_agent
    assert route in ("research_agent", "hypothesis_agent")
    assert route != "static_validate"


def test_modify_hypothesis_precedes_non_empty_candidate_queue() -> None:
    """When decision is MODIFY_HYPOTHESIS, route to research/hypothesis agent even if queue is populated."""
    cand = _dummy_candidate("cand-old")
    queued = _dummy_candidate("cand-stale")

    state = GraphStateModel(
        run_id="run-mod-hyp-queue",
        status=RunStatus.RUNNING,
        candidate=cand,
        candidate_queue=[queued],
        next_candidate_queued=True,
        research_decision=ExperimentDecision.MODIFY_HYPOTHESIS,
    ).to_state()

    route = _route_after_persist(state)
    assert route in ("research_agent", "hypothesis_agent")
    assert route != "static_validate"


def test_abandon_hypothesis_precedes_non_empty_candidate_queue() -> None:
    """When decision is ABANDON, route to research/hypothesis agent even if queue is populated."""
    cand = _dummy_candidate("cand-old")
    queued = _dummy_candidate("cand-stale")

    state = GraphStateModel(
        run_id="run-abandon-queue",
        status=RunStatus.RUNNING,
        candidate=cand,
        candidate_queue=[queued],
        next_candidate_queued=True,
        research_decision=ExperimentDecision.ABANDON,
    ).to_state()

    route = _route_after_persist(state)
    assert route in ("research_agent", "hypothesis_agent")
    assert route != "static_validate"


def test_continue_hypothesis_processes_queued_candidates_first() -> None:
    """When decision is CONTINUE_HYPOTHESIS, candidate_queue routes to static_validate."""
    cand = _dummy_candidate("cand-old")
    queued = _dummy_candidate("cand-next")

    state = GraphStateModel(
        run_id="run-continue-queue",
        status=RunStatus.RUNNING,
        candidate=cand,
        candidate_queue=[queued],
        next_candidate_queued=True,
        research_decision=ExperimentDecision.CONTINUE_HYPOTHESIS,
    ).to_state()

    route = _route_after_persist(state)
    assert route == "static_validate"


def test_continue_hypothesis_routes_to_expression_when_queue_empty() -> None:
    """When decision is CONTINUE_HYPOTHESIS and queue is empty, route to expression_agent."""
    cand = _dummy_candidate("cand-old")

    state = GraphStateModel(
        run_id="run-continue-empty",
        status=RunStatus.RUNNING,
        candidate=cand,
        candidate_queue=[],
        next_candidate_queued=False,
        research_decision=ExperimentDecision.CONTINUE_HYPOTHESIS,
    ).to_state()

    route = _route_after_persist(state)
    assert route == "expression_agent"
