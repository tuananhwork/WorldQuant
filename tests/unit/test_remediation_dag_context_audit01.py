"""Unit tests for DAG Context Lineage and State Propagation Remediation.

Verifies fixes for 5 core audit defects:
1. BUG-01: Double-Counting Experiments in persistence_nodes.py
2. BUG-03: State Drop on candidate_queue in decision_nodes.py
3. BUG-04: State Shadowing on research_decision in persistence_nodes.py
4. BUG-02: Timing/Race condition false positive FAILED in persistence_nodes.py & service.py
5. BUG-05: Pydantic Schema Hazard (None instead of {}) in expression_nodes.py
"""

from __future__ import annotations

import uuid
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest
from langgraph.graph import END

from brain_research.application.service import AutonomousRunService
from brain_research.config import Settings
from brain_research.domain.alpha import default_catalog
from brain_research.domain.models import (
    AlphaCandidate,
    CandidateExperiment,
    CandidateStatus,
    EvaluationDecision,
    ExecutionMode,
    ExperimentDecision,
    ExternalOperationStatus,
    PolicySnapshot,
    ResearchHypothesis,
    RunLimits,
    RunStatus,
    SimulationResult,
)
from brain_research.graph.nodes.decision_nodes import _research_decision
from brain_research.graph.nodes.expression_nodes import _static_validate
from brain_research.graph.nodes.persistence_nodes import (
    _persist_memory,
    _route_after_persist,
)
from brain_research.graph.state import (
    GraphState,
    GraphStateModel,
    ResearchBudget,
    initial_state,
)


def _make_sim(candidate_id: str, **kwargs: Any) -> SimulationResult:
    """Helper to build a valid SimulationResult."""
    return SimulationResult(
        operation_key=f"op-{candidate_id}",
        candidate_id=candidate_id,
        status=kwargs.pop("status", ExternalOperationStatus.SUCCEEDED),
        execution_mode=kwargs.pop("execution_mode", ExecutionMode.SIMULATED),
        **kwargs,
    )


def _make_eval(
    candidate_id: str, passed: bool = False, policy_version: str = "1.0", **kwargs: Any
) -> EvaluationDecision:
    """Helper to build a valid EvaluationDecision."""
    return EvaluationDecision(
        candidate_id=candidate_id,
        policy_version=policy_version,
        passed=passed,
        **kwargs,
    )


def _make_packet(theme: str = "price_momentum_reversal") -> dict[str, Any]:
    """Helper to build a valid research packet dictionary."""
    return {
        "packet_id": "pkt-test-01",
        "source_manifest": ["https://example.com/paper"],
        "claims": [
            {
                "claim_id": "clm-1",
                "text": "Momentum works in cross-sectional equities",
                "source_ids": ["src-1"],
                "source_tier": "academic",
                "as_of": "2026-01-01T00:00:00Z",
                "leakage_checked": True,
                "leakage_reasons": [],
            }
        ],
        "hypothesis": "Momentum anomaly",
        "created_at": "2026-01-01T00:00:00Z",
        "theme": theme,
        "target_categories": ["momentum"],
    }


def _make_base_state(**overrides: Any) -> GraphState:
    """Helper to create a valid base GraphState with standard defaults."""
    run_id = overrides.pop("run_id", f"run-test-{uuid.uuid4().hex[:8]}")
    policy = overrides.pop(
        "policy", PolicySnapshot(version="1.0", limits=RunLimits(max_iterations=5))
    )
    state = initial_state(run_id=run_id, policy=policy)
    state.update(
        {
            "catalog": default_catalog().model_dump(mode="json"),
            "adapter_mode": "test",
            "workflow_mode": "alpha_search",
            "status": RunStatus.RUNNING.value,
            "graph_status": RunStatus.RUNNING.value,
        }
    )
    state.update(overrides)
    return state


# ============================================================================
# 1. BUG-01: No Dummy Candidate Experiment Insertion in persist_memory
# ============================================================================


def test_persist_memory_does_not_insert_dummy_candidate_experiment() -> None:
    """persist_memory must NOT create dummy experiments for newly generated/pending candidates."""
    node = _persist_memory(None)

    # Create 1 legitimate completed experiment
    existing_exp = CandidateExperiment(
        experiment_id="exp-real-01",
        hypothesis_id="hyp-1",
        candidate=AlphaCandidate(
            candidate_id="cand-done-01",
            expression="rank(close)",
            fingerprint="fp-cand-done-01",
            status=CandidateStatus.EVALUATED,
        ),
        simulation=_make_sim("cand-done-01", metrics={"sharpe": 0.85}),
        evaluation=_make_eval("cand-done-01", passed=False),
    )

    # Current candidate is a newly created candidate (e.g. from research_decision or popped from queue)
    new_cand = AlphaCandidate(
        candidate_id="cand-new-02",
        expression="rank(close / open)",
        fingerprint="fp-cand-new-02",
        status=CandidateStatus.STATIC_VALID,
    )

    state = _make_base_state(
        experiments=[existing_exp.model_dump(mode="json")],
        candidate=new_cand.model_dump(mode="json"),
        candidate_id=new_cand.candidate_id,
        simulation=None,
        evaluation=None,
    )

    output = node(state)

    # If experiments is updated in output, verify its length and items
    if "experiments" in output:
        output_exps = output["experiments"]
        assert len(output_exps) == 1, f"Expected 1 experiment, got {len(output_exps)}"
        assert output_exps[0]["experiment_id"] == "exp-real-01"
        for exp in output_exps:
            reasons = exp.get("rejection_reasons") or []
            assert "STATIC_VALID" not in reasons, (
                "Dummy experiment with STATIC_VALID rejection reason was inserted!"
            )

    # Also verify research_memory inside output does not contain dummy candidate experiment
    if "research_memory" in output:
        mem_exps = output["research_memory"].get("experiments", [])
        assert len(mem_exps) == 1
        assert mem_exps[0]["experiment_id"] == "exp-real-01"


# ============================================================================
# 2. BUG-03: Preserve candidate_queue on Escalation / Settings Mutation
# ============================================================================


def test_research_decision_preserves_candidate_queue_on_pnl_escalation() -> None:
    """research_decision must preserve candidate_queue when candidate has high PnL (> $200k) or concentration issues."""
    cand = AlphaCandidate(
        candidate_id="cand-high-pnl",
        expression="rank(ts_decay_linear(returns, 10))",
        fingerprint="fp-cand-high-pnl",
        status=CandidateStatus.EVALUATED,
        hypothesis_id="hyp-1",
    )
    sim = _make_sim(
        "cand-high-pnl",
        metrics={"pnl": 350000.0, "sharpe": 0.72, "turnover": 0.08, "fitness": 0.65},
        checks=[{"name": "CONCENTRATED_WEIGHT", "result": "FAIL"}],
    )
    eval_dec = _make_eval(
        "cand-high-pnl",
        passed=False,
        rejection_reasons=["CONCENTRATED_WEIGHT"],
    )

    queued_cand_1 = AlphaCandidate(
        candidate_id="cand-queued-01",
        expression="rank(ts_rank(volume, 5))",
        fingerprint="fp-cand-queued-01",
        status=CandidateStatus.STATIC_VALID,
        hypothesis_id="hyp-1",
    )
    queued_cand_2 = AlphaCandidate(
        candidate_id="cand-queued-02",
        expression="rank(ts_mean(close, 20))",
        fingerprint="fp-cand-queued-02",
        status=CandidateStatus.STATIC_VALID,
        hypothesis_id="hyp-1",
    )

    state = _make_base_state(
        candidate=cand.model_dump(mode="json"),
        candidate_id=cand.candidate_id,
        simulation=sim.model_dump(mode="json"),
        evaluation=eval_dec.model_dump(mode="json"),
        candidate_queue=[
            queued_cand_1.model_dump(mode="json"),
            queued_cand_2.model_dump(mode="json"),
        ],
        current_hypothesis=ResearchHypothesis(
            hypothesis_id="hyp-1", statement="Momentum hypothesis"
        ).model_dump(mode="json"),
    )

    from unittest.mock import MagicMock

    from brain_research.agents.alpha_agent import AlphaAgent
    from brain_research.domain.models import (
        AlphaRefinementResponse,
        RefinedAlphaCandidate,
    )

    mock_client = MagicMock()
    mock_client.complete_json.return_value = AlphaRefinementResponse(
        economic_analysis="Neutralized",
        refined_candidates=[
            RefinedAlphaCandidate(
                expression="group_neutralize(rank(ts_decay_linear(returns, 10)), subindustry)",
                rationale="Neutralized",
            )
        ],
    )
    mock_agent = AlphaAgent(
        generator=None, catalog=default_catalog(), client=mock_client
    )
    output = _research_decision(state, alpha_agent=mock_agent)

    assert output.get("research_decision") == ExperimentDecision.MUTATE_CANDIDATE.value
    assert output.get("next_candidate_queued") is True
    # The queue must NOT be wiped to []
    out_queue = output.get("candidate_queue", [])
    assert len(out_queue) >= 2, f"candidate_queue was dropped! Length: {len(out_queue)}"
    queue_ids = [
        c.get("candidate_id") if isinstance(c, dict) else c.candidate_id
        for c in out_queue
    ]
    assert "cand-queued-01" in queue_ids
    assert "cand-queued-02" in queue_ids


# ============================================================================
# 3. BUG-04: Preserve research_decision in persist_memory for Router
# ============================================================================


@pytest.mark.parametrize(
    ("decision", "with_packet", "expected_route"),
    [
        (ExperimentDecision.CONTINUE_HYPOTHESIS, False, "expression_agent"),
        (ExperimentDecision.MODIFY_HYPOTHESIS, True, "hypothesis_agent"),
        (ExperimentDecision.MODIFY_HYPOTHESIS, False, "research_agent"),
        (ExperimentDecision.NEW_HYPOTHESIS, True, "hypothesis_agent"),
        (ExperimentDecision.NEW_HYPOTHESIS, False, "research_agent"),
        (ExperimentDecision.PROMOTE, False, END),
        (ExperimentDecision.PORTFOLIO_TEST, False, END),
    ],
)
def test_persist_memory_preserves_research_decision_for_router(
    decision: ExperimentDecision, with_packet: bool, expected_route: str
) -> None:
    """persist_memory must NOT shadow research_decision to None before _route_after_persist."""
    node = _persist_memory(None)

    hyp = ResearchHypothesis(
        hypothesis_id="hyp-1",
        statement="Test hypothesis",
        tags=["price_momentum_reversal"],
        target_categories=["momentum"],
    )
    queued_hyp = ResearchHypothesis(
        hypothesis_id="hyp-2",
        statement="Queued hypothesis",
        tags=["price_momentum_reversal"],
        target_categories=["momentum"],
    )

    state = _make_base_state(
        research_decision=decision.value,
        current_hypothesis=hyp.model_dump(mode="json"),
        hypotheses=[hyp.model_dump(mode="json")],
        hypothesis_queue=[queued_hyp.model_dump(mode="json")],
        research_packet=_make_packet("price_momentum_reversal")
        if with_packet
        else None,
        candidate_queue=[],
        next_candidate_queued=False,
        experiments=[],
        research_budget=ResearchBudget(max_total_experiments=10).model_dump(
            mode="json"
        ),
    )

    output = node(state)

    # State output must preserve the research_decision
    assert output.get("research_decision") == decision.value, (
        f"research_decision was shadowed to {output.get('research_decision')} instead of {decision.value}"
    )

    # Merged state passed to router
    merged_state = dict(state)
    merged_state.update(output)
    next_node = _route_after_persist(merged_state)
    assert next_node == expected_route, (
        f"Router routed to {next_node}, expected {expected_route}"
    )


# ============================================================================
# 4. BUG-02: Timing/Race condition and Clean Terminal State
# ============================================================================


def test_persist_memory_finalizes_completed_without_submission_when_budget_exhausted() -> (
    None
):
    """When experiments reach max_total_experiments, persist_memory must set COMPLETED_WITHOUT_SUBMISSION."""
    node = _persist_memory(None)

    exps = [
        CandidateExperiment(
            experiment_id=f"exp-{i}",
            hypothesis_id="hyp-1",
            candidate=AlphaCandidate(
                candidate_id=f"cand-{i}",
                expression=f"rank(close + {i})",
                fingerprint=f"fp-cand-{i}",
            ),
            simulation=_make_sim(f"cand-{i}"),
            evaluation=_make_eval(f"cand-{i}", passed=False),
        )
        for i in range(10)
    ]

    queued_cand = AlphaCandidate(
        candidate_id="cand-extra-queued",
        expression="rank(open)",
        fingerprint="fp-cand-extra-queued",
        status=CandidateStatus.STATIC_VALID,
    )

    state = _make_base_state(
        experiments=[e.model_dump(mode="json") for e in exps],
        research_budget=ResearchBudget(max_total_experiments=10).model_dump(
            mode="json"
        ),
        candidate=exps[-1].candidate.model_dump(mode="json"),
        candidate_queue=[queued_cand.model_dump(mode="json")],
        next_candidate_queued=False,
        status=RunStatus.RUNNING.value,
        graph_status=RunStatus.RUNNING.value,
    )

    output = node(state)

    # persist_memory must transition status to COMPLETED_WITHOUT_SUBMISSION and NOT pop candidate
    assert output.get("status") == RunStatus.COMPLETED_WITHOUT_SUBMISSION.value
    assert output.get("graph_status") == RunStatus.COMPLETED_WITHOUT_SUBMISSION.value
    assert output.get("next_candidate_queued") is False

    merged_state = dict(state)
    merged_state.update(output)
    route = _route_after_persist(merged_state)
    assert route == END


def test_service_defensively_reconciles_running_state_when_budget_fulfilled(
    tmp_path: Path,
) -> None:
    """AutonomousRunService must defensively reconcile RUNNING to COMPLETED_WITHOUT_SUBMISSION if budget reached."""
    service = AutonomousRunService(
        Settings(
            database_url=f"sqlite:///{tmp_path / 'reconcile.db'}",
            wqb_adapter_mode="fixture",
            artifact_root=str(tmp_path / "artifacts"),
            notification_path=str(tmp_path / "notifications.jsonl"),
            emergency_stop_path=str(tmp_path / "emergency_stop.json"),
            policy_approval_path=str(tmp_path / "policy_approval.json"),
        )
    )

    exps = [
        CandidateExperiment(
            experiment_id=f"exp-{i}",
            hypothesis_id="hyp-1",
            candidate=AlphaCandidate(
                candidate_id=f"cand-{i}",
                expression=f"rank(close + {i})",
                fingerprint=f"fp-cand-{i}",
            ),
            simulation=_make_sim(f"cand-{i}"),
            evaluation=_make_eval(f"cand-{i}", passed=False),
        )
        for i in range(10)
    ]

    # Simulate a GraphStateModel returned with status RUNNING despite having 10/10 experiments
    running_state = GraphStateModel(
        run_id="run-service-reconcile-test",
        status=RunStatus.RUNNING,
        graph_status=RunStatus.RUNNING.value,
        current_node="persist_memory",
        experiments=exps,
        research_budget=ResearchBudget(max_total_experiments=10),
        policy=PolicySnapshot(version="1.0", limits=RunLimits(max_iterations=5)),
    )

    # Create mock execution result
    class DummyCompiledGraph:
        def invoke(self, *args: Any, **kwargs: Any) -> dict[str, Any]:
            return running_state.to_state()

    with patch(
        "brain_research.application.service.build_autonomous_workflow",
        return_value=DummyCompiledGraph(),
    ):
        result = service.run_once(run_id="run-service-reconcile-test")

    assert result.status == RunStatus.COMPLETED_WITHOUT_SUBMISSION
    assert result.graph_status == RunStatus.COMPLETED_WITHOUT_SUBMISSION.value
    # Ensure it was NOT finalized with GRAPH_RETURNED_NON_TERMINAL
    if result.terminal_summary:
        assert result.terminal_summary.terminal_reason != "GRAPH_RETURNED_NON_TERMINAL"


# ============================================================================
# 5. BUG-05: Pydantic Schema Hazards (None instead of {} for Simulation/Eval)
# ============================================================================


def test_static_validate_pop_queue_uses_none_for_simulation_and_evaluation() -> None:
    """static_validate must set simulation and evaluation to None (not {}) when popping candidate."""
    prev_cand = AlphaCandidate(
        candidate_id="cand-01",
        expression="invalid_syntax(((",
        fingerprint="fp-cand-01",
        status=CandidateStatus.REJECTED_EARLY,
    )
    queued_cand = AlphaCandidate(
        candidate_id="cand-02",
        expression="rank(open)",
        fingerprint="fp-cand-02",
        status=CandidateStatus.STATIC_VALID,
    )

    state = _make_base_state(
        candidate=prev_cand.model_dump(mode="json"),
        candidate_id=prev_cand.candidate_id,
        candidate_queue=[queued_cand.model_dump(mode="json")],
        next_candidate_queued=False,
        simulation=_make_sim("cand-01").model_dump(mode="json"),
        evaluation=_make_eval("cand-01", passed=False).model_dump(mode="json"),
    )

    output = _static_validate(state)

    assert output.get("simulation") is None
    assert output.get("evaluation") is None
    assert output.get("candidate_id") == "cand-02"
    assert output.get("candidate_queue") == []

    # Pydantic validation of merged state must succeed cleanly
    merged_state = dict(state)
    merged_state.update(output)
    validated_model = GraphStateModel.from_state(merged_state)
    assert validated_model.simulation is None
    assert validated_model.evaluation is None
    assert validated_model.candidate is not None
    assert validated_model.candidate.candidate_id == "cand-02"
