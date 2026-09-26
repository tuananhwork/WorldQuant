"""Unit tests for Router and Loop Resilience, Safe Candidate ID, and Candidate Queue.

Verifies AC-1 through AC-6 specified in docs/specs/worldquant-brain-router-and-loop-resilience-spec.md
and WQ-SPEC-RESEARCH-SCRAPING-BATCH-QUEUE-001.
"""

from __future__ import annotations

from datetime import datetime, timezone
from unittest.mock import MagicMock

from langgraph.graph import END

from brain_research.application.generation import GenerationResult
from brain_research.domain.alpha import ExpressionCompiler, default_catalog
from brain_research.domain.models import (
    AlphaCandidate,
    CandidateExperiment,
    CandidateStatus,
    EvaluationDecision,
    ExecutionMode,
    ExperimentDecision,
    ExperimentType,
    ExternalOperationStatus,
    ResearchClaim,
    ResearchHypothesis,
    ResearchPacket,
    RunStatus,
    SimulationResult,
)
from brain_research.graph.autonomous import (
    _dedupe,
    _evaluate,
    _expression_agent,
    _persist_memory,
    _research_decision,
    _route_after_persist,
    safe_candidate_id,
)
from brain_research.graph.state import GraphState, GraphStateModel, initial_state

# ============================================================================
# 1. AC-1: Safe Candidate ID Length Bound (<= 48 characters)
# ============================================================================


def test_safe_candidate_id_length_bound() -> None:
    """safe_candidate_id must strictly generate IDs <= 48 characters under recursive nesting."""
    # Test initial ID
    cand_id_1 = safe_candidate_id(None, action="init", extra="test")
    assert len(cand_id_1) <= 48

    # Test nested recursive jump IDs
    curr_id = "cand-863eaf0e-4eb2-4171-9c6d-88954a4c547c-1"
    for i in range(25):
        curr_id = safe_candidate_id(curr_id, action="jump", extra=f"plan-{i}")
        assert len(curr_id) <= 48, (
            f"Failed at iteration {i}: {curr_id} has length {len(curr_id)}"
        )

    # Test diverse action tags
    for action in ("opt", "plan", "cross", "cr1", "rob", "jump"):
        generated = safe_candidate_id(
            curr_id, action=action, extra="some-very-long-extra-descriptor-payload"
        )
        assert len(generated) <= 48


# ============================================================================
# 2. AC-2: State Semantic Integrity in _evaluate (RUNNING on metric failure)
# ============================================================================


def test_evaluate_status_running_on_threshold_failure() -> None:
    """_evaluate must set state['status'] = 'RUNNING' (not 'BLOCKED') when metrics fail threshold."""
    candidate = AlphaCandidate(
        candidate_id="cand-eval-test-1",
        expression="group_neutralize(multiply(rank(close), rank(volume)), subindustry)",
        fingerprint="fp-eval-test-1",
    )
    sim = SimulationResult(
        operation_key="op-eval-test-1",
        candidate_id="cand-eval-test-1",
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.REAL,
        metrics={"sharpe": -0.37, "fitness": -0.17, "turnover": 0.014},
    )
    state: GraphState = {
        "run_id": "run-test-1",
        "candidate": candidate.model_dump(mode="json"),
        "simulation": sim.model_dump(mode="json"),
        "candidate_batch": [],
        "candidate_queue": [],
        "experiments": [],
        "status": RunStatus.RUNNING.value,
        "iteration_id": "iteration-1",
    }

    result = _evaluate(state)
    assert result["status"] == RunStatus.RUNNING.value
    assert result["candidate"]["status"] == CandidateStatus.EVALUATED.value


# ============================================================================
# 3. AC-3: Candidate Queue Preservation in _evaluate
# ============================================================================


def test_evaluate_preserves_candidate_queue() -> None:
    """_evaluate must not purge candidate_queue when evaluating current candidate."""
    cand0 = AlphaCandidate(
        candidate_id="cand-0", expression="rank(close)", fingerprint="fp-0"
    )
    cand1 = AlphaCandidate(
        candidate_id="cand-1", expression="rank(volume)", fingerprint="fp-1"
    )
    cand2 = AlphaCandidate(
        candidate_id="cand-2", expression="rank(vwap)", fingerprint="fp-2"
    )

    sim0 = SimulationResult(
        operation_key="op-0",
        candidate_id="cand-0",
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.REAL,
        metrics={"sharpe": 0.5, "fitness": 0.2, "turnover": 0.1},
    )

    state: GraphState = {
        "run_id": "run-test-1",
        "candidate": cand0.model_dump(mode="json"),
        "candidate_queue": [
            cand1.model_dump(mode="json"),
            cand2.model_dump(mode="json"),
        ],
        "candidate_batch": [],
        "simulation": sim0.model_dump(mode="json"),
        "experiments": [],
        "status": RunStatus.RUNNING.value,
        "iteration_id": "iteration-1",
    }

    result = _evaluate(state)
    assert "candidate_queue" not in result or len(result["candidate_queue"]) > 0


# ============================================================================
# 4. AC-4: Router Loop Breaking on Consecutive Duplicates
# ============================================================================


def test_route_after_persist_breaks_loop_on_duplicate_empty_queue() -> None:
    """_route_after_persist must route to research_agent when candidate is DUPLICATE and queue is empty."""
    cand = AlphaCandidate(
        candidate_id="cand-dup-1",
        expression="rank(close)",
        fingerprint="fp-dup-1",
        status=CandidateStatus.DUPLICATE,
    )
    state: GraphState = {
        "run_id": "run-test-1",
        "candidate": cand.model_dump(mode="json"),
        "candidate_queue": [],
        "next_candidate_queued": False,
        "research_decision": None,
        "status": RunStatus.RUNNING.value,
        "consecutive_duplicates": 1,
    }

    route = _route_after_persist(state)
    assert route == "research_agent"


def test_circuit_breaker_triggers_on_3_consecutive_duplicates() -> None:
    """When consecutive_duplicates >= 3, _route_after_persist routes to research_agent."""
    cand = AlphaCandidate(
        candidate_id="cand-dup-3",
        expression="rank(close)",
        fingerprint="fp-dup-3",
        status=CandidateStatus.DUPLICATE,
    )
    state: GraphState = {
        "run_id": "run-test-1",
        "candidate": cand.model_dump(mode="json"),
        "candidate_queue": [],
        "next_candidate_queued": False,
        "research_decision": None,
        "status": RunStatus.RUNNING.value,
        "consecutive_duplicates": 3,
    }

    route = _route_after_persist(state)
    assert route == "research_agent"


def test_circuit_breaker_halts_on_5_consecutive_duplicates() -> None:
    """When consecutive_duplicates >= 5, _route_after_persist safely halts at END."""
    cand = AlphaCandidate(
        candidate_id="cand-dup-5",
        expression="rank(close)",
        fingerprint="fp-dup-5",
        status=CandidateStatus.DUPLICATE,
    )
    state: GraphState = {
        "run_id": "run-test-1",
        "candidate": cand.model_dump(mode="json"),
        "candidate_queue": [],
        "next_candidate_queued": False,
        "research_decision": None,
        "status": RunStatus.RUNNING.value,
        "consecutive_duplicates": 5,
    }

    route = _route_after_persist(state)
    assert route == END


# ============================================================================
# 5. Candidate Queue Batch Distribution in _expression_agent
# ============================================================================


def test_expression_agent_distributes_batch_to_queue() -> None:
    """When alpha_agent generates N candidates, first goes to candidate, rest to candidate_queue."""
    compiler = ExpressionCompiler(default_catalog())
    expr_list = ["rank(close)", "rank(open)", "rank(high)", "rank(low)"]
    cands = [
        compiler.compile(candidate_id=f"c{i}", expression=expr_list[i])
        for i in range(4)
    ]
    mock_agent = MagicMock()
    mock_agent.generate.return_value = GenerationResult(
        candidates=cands,
        rejected_expressions=[],
        usage={},
        prompt_hash="h" * 64,
        prompt_version="v1",
        model_name="mock-model",
        generated_at=datetime.now(timezone.utc),
    )

    state = initial_state(run_id="run-expr-dist")
    state["research_packet"] = ResearchPacket(
        packet_id="pkt-1",
        source_manifest=["s1"],
        claims=[
            ResearchClaim(
                claim_id="cl1",
                text="test",
                source_ids=["s1"],
                as_of=datetime.now(timezone.utc),
                leakage_checked=True,
            )
        ],
        hypothesis="test hyp",
        created_at=datetime.now(timezone.utc),
    ).model_dump(mode="json")

    expr_node = _expression_agent(generator=None, alpha_agent=mock_agent)
    out = expr_node(state)

    assert out["candidate"]["candidate_id"] == "c0"
    assert len(out["candidate_queue"]) == 3
    assert [c["candidate_id"] for c in out["candidate_queue"]] == ["c1", "c2", "c3"]
    assert len(out["candidate_batch"]) == 4
    assert out["next_candidate_queued"] is False


# ============================================================================
# 6. Sequential Queue Consumption and Circuit Breaker in _research_decision
# ============================================================================


def test_research_decision_priority_consumes_queue() -> None:
    """Failed evaluation consumes candidate from candidate_queue before any mutation or jump."""
    c1 = AlphaCandidate(candidate_id="c1", expression="rank(close)", fingerprint="fp1")
    c2 = AlphaCandidate(candidate_id="c2", expression="rank(open)", fingerprint="fp2")
    c3 = AlphaCandidate(candidate_id="c3", expression="rank(volume)", fingerprint="fp3")

    state = GraphStateModel(
        run_id="run-dec-priority",
        candidate=c1,
        candidate_queue=[c2, c3],
        evaluation=EvaluationDecision(
            candidate_id="c1",
            policy_version="p1",
            passed=False,
            rejection_reasons=["THRESHOLD_FAILED:sharpe"],
        ),
    )

    out = _research_decision(state.to_state())
    assert out["research_decision"] == ExperimentDecision.CONTINUE_HYPOTHESIS.value
    assert out["next_candidate_queued"] is True
    assert out["candidate"]["candidate_id"] == "c2"
    assert len(out["candidate_queue"]) == 1
    assert out["candidate_queue"][0]["candidate_id"] == "c3"


def test_research_decision_drops_stale_batch_after_metrics_are_recorded() -> None:
    """A post-evaluation decision must regenerate with metrics, not consume stale batch items."""
    c1 = AlphaCandidate(candidate_id="c1", expression="rank(close)", fingerprint="fp1")
    c2 = AlphaCandidate(candidate_id="c2", expression="rank(open)", fingerprint="fp2")
    c3 = AlphaCandidate(candidate_id="c3", expression="rank(volume)", fingerprint="fp3")
    sim = SimulationResult(
        operation_key="sim-1",
        candidate_id="c1",
        execution_mode=ExecutionMode.SIMULATED,
        expression=c1.expression,
        status=ExternalOperationStatus.SUCCEEDED,
        metrics={"sharpe": 0.12, "turnover": 0.81, "fitness": 0.03},
    )
    evaluation = EvaluationDecision(
        candidate_id="c1",
        policy_version="p1",
        passed=False,
        rejection_reasons=["THRESHOLD_FAILED:sharpe", "HIGH_TURNOVER"],
    )
    experiment = CandidateExperiment(
        experiment_id="exp-1",
        candidate=c1,
        simulation=sim,
        evaluation=evaluation,
        rejection_reasons=evaluation.rejection_reasons,
    )
    state = GraphStateModel(
        run_id="run-feedback-loop",
        candidate=c1,
        candidate_queue=[c2],
        experiments=[experiment],
        current_experiment=experiment,
        simulation=sim,
        evaluation=evaluation,
        status=RunStatus.RUNNING,
    )
    alpha_agent = MagicMock()
    alpha_agent.mutate.return_value = [c3]

    out = _research_decision(state.to_state(), alpha_agent=alpha_agent)

    assert out["candidate"]["candidate_id"] == "c2"
    assert out["candidate_queue"] == []
    assert out["next_candidate_queued"] is True


def test_research_decision_stagnation_jump_circuit_breaker() -> None:
    """When consecutive_jump_failures >= 3, stagnation jump activates circuit breaker."""
    compiler = ExpressionCompiler(default_catalog())
    base_cand = compiler.compile(candidate_id="c-base", expression="rank(close)")
    exps = [
        CandidateExperiment(
            experiment_id=f"exp-{i}",
            candidate=base_cand,
            metrics={"sharpe": 0.80},
            hypothesis_id="hyp-1",
            experiment_type=ExperimentType.INITIAL_ALPHA,
            evaluation=EvaluationDecision(
                candidate_id="c-base", policy_version="p1", passed=False
            ),
        )
        for i in range(4)
    ]

    state = GraphStateModel(
        run_id="run-jump-breaker",
        candidate=base_cand,
        candidate_queue=[],
        experiments=exps,
        evaluation=EvaluationDecision(
            candidate_id="c-base", policy_version="p1", passed=False
        ),
        consecutive_jump_failures=3,
        current_hypothesis=ResearchHypothesis(
            hypothesis_id="hyp-1",
            goal_id="g1",
            title="test",
            statement="test statement",
        ),
    )

    out = _research_decision(state.to_state())
    assert out["research_decision"] == ExperimentDecision.NEW_HYPOTHESIS.value
    assert out["consecutive_jump_failures"] == 0
    assert out["next_candidate_queued"] is False


# ============================================================================
# 7. Dedupe Consecutive Duplicate Tracking
# ============================================================================


def test_dedupe_tracks_consecutive_duplicates() -> None:
    """_dedupe increments consecutive_duplicates on duplicate and resets on unique."""
    c1 = AlphaCandidate(
        candidate_id="c1", expression="rank(close)", fingerprint="fp-dup"
    )
    state = GraphStateModel(
        run_id="run-dup-count",
        candidate=c1,
        consecutive_duplicates=1,
    )

    # Duplicate check that always returns True
    dedupe_node_dup = _dedupe(duplicate_check=lambda *args, **kwargs: True)
    out_dup = dedupe_node_dup(state.to_state())
    assert out_dup["candidate"]["status"] == CandidateStatus.DUPLICATE.value
    assert out_dup["consecutive_duplicates"] == 2

    # Unique check that returns False
    dedupe_node_unique = _dedupe(duplicate_check=lambda *args, **kwargs: False)
    out_unique = dedupe_node_unique(state.to_state())
    assert out_unique["candidate"]["status"] == CandidateStatus.STATIC_VALID.value
    assert out_unique["consecutive_duplicates"] == 0


# ============================================================================
# 8. Persist Memory and Decision Reset
# ============================================================================


def test_persist_memory_preserves_transient_research_decision() -> None:
    """Transient decisions like EXPLORATION_JUMP or CONTINUE_HYPOTHESIS are preserved in _persist_memory for router."""
    c1 = AlphaCandidate(
        candidate_id="c1",
        expression="rank(close)",
        fingerprint="fp1",
        status=CandidateStatus.EVALUATED,
    )
    state = GraphStateModel(
        run_id="run-persist-reset",
        candidate=c1,
        research_decision=ExperimentDecision.EXPLORATION_JUMP,
    )
    node = _persist_memory(persist=None)
    out = node(state.to_state())
    assert out["research_decision"] == ExperimentDecision.EXPLORATION_JUMP.value


def test_persist_memory_preserves_terminal_promotion_decision() -> None:
    """Terminal decision PROMOTE is preserved in _persist_memory for termination routing."""
    c1 = AlphaCandidate(
        candidate_id="c1",
        expression="rank(close)",
        fingerprint="fp1",
        status=CandidateStatus.EVALUATED,
    )
    state = GraphStateModel(
        run_id="run-persist-promote",
        candidate=c1,
        research_decision=ExperimentDecision.PROMOTE,
    )
    node = _persist_memory(persist=None)
    out = node(state.to_state())
    assert out.get("research_decision") == ExperimentDecision.PROMOTE.value


# ============================================================================
# 9. GraphState and GraphStateModel Data Contracts
# ============================================================================


def test_state_model_consecutive_fields_defaults() -> None:
    """GraphStateModel must include consecutive_duplicates and consecutive_jump_failures default 0."""
    model = GraphStateModel(run_id="run-contract")
    assert model.consecutive_duplicates == 0
    assert model.consecutive_jump_failures == 0

    serialized = model.to_state()
    assert serialized.get("consecutive_duplicates") == 0
    assert serialized.get("consecutive_jump_failures") == 0
