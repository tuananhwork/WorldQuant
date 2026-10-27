from unittest.mock import MagicMock

import httpx
import pytest

from brain_research.application.llm import LLMContractError, OpenAICompatibleClient
from brain_research.application.service import AutonomousRunService
from brain_research.config import Settings
from brain_research.domain.models import (
    AlphaCandidate,
    CandidateExperiment,
    ExperimentDecision,
    ExperimentPlan,
    ExperimentType,
)
from brain_research.domain.models_core import CandidateStatus, ExternalOperationStatus
from brain_research.domain.models_execution import EvaluationDecision, SimulationResult
from brain_research.domain.models_research import ResearchHypothesis
from brain_research.domain.run_events import _with_event
from brain_research.domain.run_state import GraphStateModel, initial_state
from brain_research.graph.nodes.common_contract_binding import (
    _bind_candidate_to_current_contract,
)
from brain_research.graph.nodes.decision_nodes import _research_decision
from brain_research.graph.nodes.hypothesis_contract import (
    _align_hypothesis_to_allocation,
    _scope_hypothesis_to_run,
)
from brain_research.graph.nodes.hypothesis_contract_mismatches import (
    _allocation_contract_mismatches,
)
from brain_research.graph.nodes.persistence_nodes import _persist_memory
from brain_research.graph.nodes.persistence_routes import _route_after_research_decision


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


def test_persist_memory_persists_completed_without_submission_terminal_state() -> None:
    candidate = AlphaCandidate(
        candidate_id="candidate-terminal",
        expression="rank(close)",
        fingerprint="terminal-fingerprint",
        status=CandidateStatus.EVALUATED,
    )
    state = GraphStateModel(
        run_id="run-terminal-persistence",
        candidate=candidate,
        research_decision=ExperimentDecision.ABANDON,
    )
    persisted: list[GraphStateModel] = []

    output = _persist_memory(persist=lambda item: persisted.append(item))(
        state.to_state()
    )

    assert output["status"] == "COMPLETED_WITHOUT_SUBMISSION"
    assert output["graph_status"] == "COMPLETED_WITHOUT_SUBMISSION"
    assert output["terminal_summary"]["submission_status"] == "NOT_SUBMITTED"
    assert len(persisted) == 1
    assert persisted[0].status.value == "COMPLETED_WITHOUT_SUBMISSION"
    assert persisted[0].terminal_summary is not None
    assert persisted[0].terminal_summary.submission_status == "NOT_SUBMITTED"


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
        topic=None,
        catalog={"categories": ["Fundamental", "Price Volume"]},
    )

    assert "Price Volume" in aligned.target_categories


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
        topic="fundamental_quality",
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

    assert _route_after_research_decision(state) == "research_agent"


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
    state = GraphStateModel.from_state(
        initial_state(run_id="contract-gate-test", pipeline_v2_mode="enforced")
    )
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
    state = GraphStateModel.from_state(initial_state(run_id="boundary-finalizer-test"))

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


def test_exploration_jump_propagates_allocation_contract_and_plan_lineage() -> None:
    contract = {
        "allocation_id": "alloc-test",
        "opportunity_id": "opp-quality",
        "selected_theme": "QUALITY_PROFITABILITY",
        "target_categories": ["Fundamental"],
        "target_keywords": ["operating_margin"],
        "candidate_fields": ["operating_margin", "asset_turnover"],
    }
    planner = MagicMock()
    planner.plan_next_experiment.return_value = ExperimentPlan(
        plan_id="plan-jump",
        hypothesis_id="hyp-jump",
        objective="Explore a new branch",
        experiment_type=ExperimentType.EXPLORATION_JUMP,
        proposed_expression="rank(close)",
        parameters={"legacy": True},
    )
    candidate = AlphaCandidate(
        candidate_id="candidate-stagnant",
        expression="rank(close)",
        fingerprint="stagnant-fingerprint",
    )
    hypothesis = ResearchHypothesis(
        hypothesis_id="hyp-jump",
        goal_id="goal-jump",
        statement="A persistent quality signal",
    )
    experiments = [
        CandidateExperiment(
            candidate=candidate.model_copy(update={"candidate_id": f"candidate-{idx}"}),
            metrics={"sharpe": 1.0 + (idx * 0.01)},
            experiment_type=ExperimentType.MUTATION,
        )
        for idx in range(3)
    ]
    state = GraphStateModel.from_state(initial_state(run_id="jump-contract-test"))
    state = state.model_copy(
        update={
            "allocation_contract": contract,
            "current_hypothesis": hypothesis,
            "candidate": candidate,
            "experiments": experiments,
            "current_experiment": experiments[-1],
            "experiment_plan": ExperimentPlan(
                plan_id="plan-previous",
                hypothesis_id="hyp-jump",
                objective="Previous plan",
            ),
            "simulation": SimulationResult(
                operation_key="sim-jump",
                candidate_id=candidate.candidate_id,
                status=ExternalOperationStatus.SUCCEEDED,
                execution_mode="SIMULATED",
                metrics={"sharpe": 1.01},
            ),
            "evaluation": EvaluationDecision(
                candidate_id=candidate.candidate_id,
                policy_version="test-policy",
                passed=False,
            ),
        }
    )

    result = _research_decision(state.to_state(), planner=planner)
    result_plan = result["experiment_plan"]

    assert result_plan["plan_id"] == "plan-jump"
    assert result_plan["parameters"]["allocation_contract"] == contract
    assert result["candidate"]["plan_id"] == "plan-jump"


def test_llm_provider_failure_preserves_http_diagnostic() -> None:
    client = OpenAICompatibleClient(Settings(_env_file=None, llm_max_retries=0))
    client._client.post = MagicMock(
        return_value=httpx.Response(
            503,
            request=httpx.Request("POST", "http://llm.test/chat/completions"),
            text="upstream overloaded",
        )
    )

    with pytest.raises(LLMContractError, match=r"HTTP 503.*upstream overloaded"):
        client._post_with_retries({"model": "test"})

    client.close()


def test_generation_blocked_event_preserves_structured_error() -> None:
    state = GraphStateModel.from_state(initial_state(run_id="generation-error-test"))

    result = _with_event(
        state,
        "expression_agent",
        "GENERATION_BLOCKED",
        reason="LLM_CONTRACT_OR_RUNTIME_ERROR",
        error_code="CATALOG_CONTEXT_UNSUPPORTED",
        error_type="CatalogContextUnsupportedError",
        error_message="the scoped catalog cannot support the requested hypothesis",
    )
    payload = result["audit_events"][-1]["payload"]

    assert payload["error_code"] == "CATALOG_CONTEXT_UNSUPPORTED"
    assert payload["error_type"] == "CatalogContextUnsupportedError"
    assert "scoped catalog" in payload["error_message"]
