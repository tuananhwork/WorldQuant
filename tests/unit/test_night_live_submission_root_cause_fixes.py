from brain_research.application.service import AutonomousRunService
from brain_research.domain.models import (
    AlphaCandidate,
    ExperimentPlan,
    InvestmentThemeEnum,
    ResearchHypothesis,
)
from brain_research.graph.autonomous import (
    _align_hypothesis_to_allocation,
    _allocation_contract_mismatches,
    _bind_candidate_to_current_contract,
    _route_after_research_decision,
    _scope_hypothesis_to_run,
)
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
        adapter_mode="direct_api",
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
    assert result["graph_status"] == "BLOCKED"


def test_allocation_contract_replaces_stale_theme_targets() -> None:
    hypothesis = ResearchHypothesis(
        hypothesis_id="hyp-stale-theme",
        statement="Liquidity and volatility dispersion",
        target_categories=["Price Volume"],
        target_field_keywords=["spread", "volatility"],
        target_intents=["liquidity"],
        tags=["market_microstructure"],
    )

    aligned = _align_hypothesis_to_allocation(
        hypothesis,
        theme=InvestmentThemeEnum.FUNDAMENTAL_QUALITY,
        catalog={"categories": ["Fundamental", "Price Volume"]},
    )

    assert aligned.target_categories == ["Fundamental"]
    assert "operating_income" in aligned.target_field_keywords
    assert "fundamental_quality" in aligned.tags


def test_opportunity_contract_overrides_theme_alias_targets() -> None:
    hypothesis = ResearchHypothesis(
        hypothesis_id="hyp-stale-opportunity",
        statement="Signal correlation",
        target_categories=["Price Volume"],
        target_field_keywords=["spread", "volatility"],
        target_intents=["liquidity"],
    )

    aligned = _align_hypothesis_to_allocation(
        hypothesis,
        theme=InvestmentThemeEnum.FUNDAMENTAL_QUALITY,
        catalog={"categories": ["Fundamental", "Cash Flow", "Financial Ratios"]},
        allocation={
            "metadata": {
                "target_categories": ["Fundamental", "Cash Flow", "Financial Ratios"],
                "target_keywords": ["enterprise_value", "cash_flow", "fcf", "multiple"],
            }
        },
    )

    assert aligned.target_categories == ["Fundamental", "Cash Flow", "Financial Ratios"]
    assert aligned.target_field_keywords == [
        "enterprise_value",
        "cash_flow",
        "fcf",
        "multiple",
    ]


def test_new_hypothesis_does_not_route_through_persist_memory() -> None:
    state = initial_state(run_id="new-hypothesis-route")
    state["research_decision"] = "NEW_HYPOTHESIS"

    assert _route_after_research_decision(state) == "hypothesis_agent"


def test_hypothesis_identity_is_scoped_to_run() -> None:
    hypothesis = ResearchHypothesis(
        hypothesis_id="hyp-from-previous-run",
        statement="A durable cross-sectional valuation mechanism.",
    )

    scoped = _scope_hypothesis_to_run(
        hypothesis,
        run_id="night-20260911-14",
        iteration_id="iteration-1",
    )

    assert scoped.hypothesis_id != hypothesis.hypothesis_id
    assert scoped.hypothesis_id == scoped.lineage_id


def test_allocation_contract_mismatch_is_fail_closed() -> None:
    state = GraphStateModel.from_state(initial_state(run_id="contract-gate-test"))
    state = state.model_copy(
        update={
            "allocation_contract": {
                "selected_theme": "FUNDAMENTAL_VALUATION",
                "target_categories": ["Fundamental", "Cash Flow"],
                "target_keywords": ["enterprise_value", "fcf"],
            }
        }
    )

    mismatches = _allocation_contract_mismatches(state)

    assert "ALLOCATION_CONTRACT_HYPOTHESIS_CARD_MISSING" in mismatches
    assert "ALLOCATION_CONTRACT_PACKET_MISSING" in mismatches


def test_incomplete_graph_finalizer_persists_terminal_failure() -> None:
    service = object.__new__(AutonomousRunService)
    persisted: list[GraphStateModel] = []
    service._persist = lambda state: persisted.append(state)
    state = GraphStateModel.from_state(
        initial_state(run_id="boundary-finalizer-test")
    )

    final = service._finalize_incomplete_graph(
        state,
        reason="RUN_BOUNDARY_INTERRUPTED",
        error=RuntimeError("interrupted"),
    )

    assert final.status.value == "FAILED"
    assert final.current_node == "run_boundary"
    assert final.terminal_summary is not None
    assert final.terminal_summary.submission_status == "NOT_SUBMITTED"
    assert persisted and persisted[0].status.value == "FAILED"
