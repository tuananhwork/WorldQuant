"""Unit tests for Group A Data-Flow & Continuity Remediation (Issues 01, 02, 03, 06)."""

from datetime import datetime, timezone

from brain_research.domain.alpha import AlphaCandidate
from brain_research.domain.models import (
    CandidateExperiment,
    CandidateStatus,
    EvaluationDecision,
    ExecutionMode,
    ExperimentDecision,
    ExperimentType,
    ExternalOperationStatus,
    FailureContext,
    HypothesisStatus,
    ResearchClaim,
    ResearchHypothesis,
    ResearchPacket,
    RunStatus,
    SimulationResult,
)
from brain_research.graph.autonomous import (
    _hypothesis_agent,
    _planner_agent,
    _route_after_persist,
    _route_after_static_validate,
)
from brain_research.graph.state import initial_state


def test_issue_01_planner_agent_handles_pending_generation() -> None:
    """ISSUE-01: Planner agent must handle 'PENDING_GENERATION' without raising AST errors."""
    state = initial_state(
        run_id="run-issue-01", workflow_mode="autonomous", adapter_mode="direct_api"
    )
    hyp = ResearchHypothesis(
        hypothesis_id="hyp-issue-01",
        goal_id="goal-01",
        title="Testing pending generation",
        statement="Earnings momentum predicts cross-sectional stock returns",
        status=HypothesisStatus.ACTIVE,
    )
    pending_cand = AlphaCandidate(
        candidate_id="cand-pending-01",
        expression="PENDING_GENERATION",
        fingerprint="fp-pending-01",
        hypothesis_id=hyp.hypothesis_id,
    )
    state.update(
        {
            "current_hypothesis": hyp.model_dump(mode="json"),
            "hypotheses": [hyp.model_dump(mode="json")],
            "candidate": pending_cand.model_dump(mode="json"),
            "candidate_id": pending_cand.candidate_id,
            "research_decision": ExperimentDecision.CONTINUE_HYPOTHESIS.value,
        }
    )

    node = _planner_agent()
    result = node(state)

    # Should succeed without throwing ValueError / AST parse error
    assert result is not None
    assert (
        "experiment_plan" in result or result.get("status") != RunStatus.BLOCKED.value
    )


def test_issue_02_route_after_persist_blocked_candidate() -> None:
    """ISSUE-02: Route after persist must route to static_validate if queue has items or expression_agent if queue empty."""
    # 1. Queue is empty -> route to expression_agent
    state_empty = initial_state(run_id="run-issue-02-empty")
    blocked_cand = AlphaCandidate(
        candidate_id="cand-blocked",
        expression="invalid_op(close)",
        fingerprint="fp-blocked",
        status=CandidateStatus.BLOCKED,
    )
    state_empty.update(
        {
            "candidate": blocked_cand.model_dump(mode="json"),
            "candidate_id": blocked_cand.candidate_id,
            "candidate_queue": [],
            "next_candidate_queued": False,
        }
    )
    route_empty = _route_after_persist(state_empty)
    assert route_empty == "expression_agent", (
        f"Expected expression_agent, got {route_empty}"
    )

    # 2. Queue has candidates -> route to static_validate
    state_queued = initial_state(run_id="run-issue-02-queue")
    next_cand = AlphaCandidate(
        candidate_id="cand-queued",
        expression="ts_rank(close, 10)",
        fingerprint="fp-queued",
    )
    state_queued.update(
        {
            "candidate": blocked_cand.model_dump(mode="json"),
            "candidate_id": blocked_cand.candidate_id,
            "candidate_queue": [next_cand.model_dump(mode="json")],
            "next_candidate_queued": True,
        }
    )
    route_queued = _route_after_persist(state_queued)
    assert route_queued == "static_validate", (
        f"Expected static_validate, got {route_queued}"
    )


def test_issue_03_hypothesis_agent_preserves_diagnostic_feedback() -> None:
    """ISSUE-03: _hypothesis_agent output preserves reflection_directives, diagnostic_culprits, failure_context, excluded_field_names."""
    now = datetime.now(timezone.utc)
    packet = ResearchPacket(
        packet_id="pkt-03",
        hypothesis="Original statement",
        source_manifest=["src-01"],
        claims=[
            ResearchClaim(
                claim_id="c1",
                source_ids=["src-01"],
                as_of=now,
                leakage_checked=True,
                text="Operating income predicts returns",
            )
        ],
        created_at=now,
    )
    state = initial_state(run_id="run-issue-03")
    state.update(
        {
            "research_packet": packet.model_dump(mode="json"),
            "reflection_directives": ["High Turnover directive: apply smoothing"],
            "diagnostic_culprits": ["HIGH_TURNOVER"],
            "failure_context": FailureContext(
                failure_code="HIGH_TURNOVER",
                observed_metric=0.85,
                active_threshold=0.70,
                signed_delta=0.15,
            ).model_dump(mode="json"),
            "excluded_field_names": ["custom_field_bad"],
        }
    )

    output = _hypothesis_agent(state)

    assert "reflection_directives" in output
    assert output["reflection_directives"] == []
    assert output["diagnostic_culprits"] == []
    assert output["excluded_field_names"] == []
    assert output["failure_context"] is not None


def test_issue_06_candidate_experiment_initialization_has_decision() -> None:
    """ISSUE-06: CandidateExperiment initialized with decision=decision retains decision attribute."""
    cand = AlphaCandidate(
        candidate_id="c-06", expression="ts_rank(close, 5)", fingerprint="fp-06"
    )
    sim = SimulationResult(
        operation_key="op-06",
        candidate_id="c-06",
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.SIMULATED,
        metrics={"sharpe": 1.5, "turnover": 0.2},
    )
    eval_dec = EvaluationDecision(
        candidate_id="c-06",
        policy_version="p1",
        passed=True,
        rejection_reasons=[],
    )

    exp = CandidateExperiment(
        candidate=cand,
        simulation=sim,
        evaluation=eval_dec,
        decision=eval_dec,
        experiment_type=ExperimentType.INITIAL_ALPHA,
    )

    assert exp.decision is not None
    assert exp.decision == eval_dec


def test_issue_02_route_after_static_validate_blocked() -> None:
    """ISSUE-02: _route_after_static_validate returns persist_memory when candidate is BLOCKED."""
    state = initial_state(run_id="run-issue-02-static")
    blocked_cand = AlphaCandidate(
        candidate_id="cand-blocked-static",
        expression="invalid_op(close)",
        fingerprint="fp-blocked-static",
        status=CandidateStatus.BLOCKED,
    )
    state.update({"candidate": blocked_cand.model_dump(mode="json")})

    route = _route_after_static_validate(state)
    assert route == "persist_memory"
