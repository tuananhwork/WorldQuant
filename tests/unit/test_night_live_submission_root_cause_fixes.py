from brain_research.domain.models import AlphaCandidate, ExperimentPlan
from brain_research.graph.autonomous import _bind_candidate_to_current_contract
from brain_research.graph.state import GraphStateModel, initial_state
from brain_research.graph.workflow import _with_event


def test_fixture_initial_state_preserves_shadow_pipeline_mode() -> None:
    autonomous = initial_state(
        run_id="night-live-shadow-guard",
        workflow_mode="autonomous",
        pipeline_v2_mode="shadow",
    )
    fixture = initial_state(
        run_id="fixture-shadow-allowed",
        workflow_mode="fixture",
        pipeline_v2_mode="shadow",
    )

    assert autonomous["pipeline_v2_mode"] == "shadow"
    assert fixture["pipeline_v2_mode"] == "shadow"


def test_direct_autonomous_state_does_not_seed_fixture_candidate() -> None:
    state = initial_state(
        run_id="night-live-pending-candidate",
        workflow_mode="autonomous",
        simulation_settings={"adapter_mode": "direct_api"},
    )

    assert state["candidate"]["candidate_id"].startswith("candidate-pending-")
    assert state["candidate"]["expression"] == "PENDING_GENERATION"


def test_candidate_binding_preserves_active_experiment_plan_id() -> None:
    state = GraphStateModel.from_state(initial_state(run_id="plan-lineage-test"))
    state = state.model_copy(
        update={
            "experiment_plan": ExperimentPlan(
                plan_id="plan-123",
                hypothesis_id="hyp-123",
                objective="Test plan lineage",
            )
        }
    )
    candidate = AlphaCandidate(
        candidate_id="candidate-123",
        expression="rank(close)",
        fingerprint="fingerprint-123",
    )

    bound = _bind_candidate_to_current_contract(state, candidate)

    assert bound is not None
    assert bound.plan_id == "plan-123"


def test_expression_gate_terminal_summary_marks_candidate_not_attempted() -> None:
    state = GraphStateModel.from_state(initial_state(run_id="terminal-summary-test"))

    result = _with_event(
        state,
        "expression_agent",
        "GENERATION_BLOCKED",
        reason="no valid candidate generated",
    )

    summary = result["terminal_summary"]
    assert summary["candidate_disposition"] == "BLOCKED"
    assert summary["simulation_attempted"] is False
    assert summary["evaluation_status"] == "NOT_ATTEMPTED"
