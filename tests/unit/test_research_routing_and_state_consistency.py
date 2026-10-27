"""Preflight routing, bounded logging, and research state consistency."""

from typing import Any

from brain_research.application.ast_validator import StrictAstPreflightValidator
from brain_research.application.optimizer import OptimizationResult
from brain_research.application.run_logging import prune_state_for_logging
from brain_research.domain.alpha import AlphaCandidate, CandidateStatus, default_catalog
from brain_research.domain.alpha_default_catalog import BrainCatalog, CatalogField
from brain_research.graph.nodes.decision_promotion import _optimize_agent
from brain_research.graph.nodes.persistence_nodes import (
    _route_after_preflight as _route_after_preflight_persistence,
)
from brain_research.graph.submission_workflow import (
    _route_after_preflight as _route_after_preflight_workflow,
)


def test_route_after_preflight_none_submission_request():
    """Verify that _route_after_preflight returns persist_memory/end when submission_request is None."""
    state: dict[str, Any] = {
        "run_id": "run-test",
        "iteration_id": "iteration-1",
        "submission_request": None,
        "status": "COMPLETED_WITHOUT_SUBMISSION",
    }
    # In persistence_nodes, it should return 'persist_memory'
    assert _route_after_preflight_persistence(state) == "persist_memory"
    # In workflow, it should return 'end'
    assert _route_after_preflight_workflow(state) == "end"


def test_route_after_preflight_valid_submission_request():
    """Verify that _route_after_preflight returns browser_submit when submission_request is present."""
    state: dict[str, Any] = {
        "run_id": "run-test",
        "iteration_id": "iteration-1",
        "submission_request": {"alpha_id": "alpha-123", "candidate_id": "cand-1"},
        "status": "RUNNING",
    }
    assert _route_after_preflight_persistence(state) == "browser_submit"
    assert _route_after_preflight_workflow(state) == "browser_submit"


def test_prune_state_for_logging_strips_catalog_and_memory():
    """Verify that prune_state_for_logging compresses bulky catalog and memory fields."""
    large_catalog = {
        "catalog_version": "v1",
        "fields": [
            {"name": f"field_{i}", "category": "cat", "description": "desc" * 50}
            for i in range(1000)
        ],
    }
    large_memory = {
        "findings": [
            {"id": f"find_{i}", "text": "finding text" * 100} for i in range(100)
        ]
    }
    state: dict[str, Any] = {
        "run_id": "run-test",
        "iteration_id": "iteration-1",
        "candidate": {"candidate_id": "cand-1", "expression": "rank(close)"},
        "catalog": large_catalog,
        "research_memory": large_memory,
        "experiments": [{"exp_id": "exp-1"}],
    }
    pruned = prune_state_for_logging(state)
    assert "catalog" in pruned
    # Catalog should be summarized, not 1000 items
    assert isinstance(pruned["catalog"], dict)
    assert "fields" not in pruned["catalog"] or len(pruned["catalog"]["fields"]) <= 10
    assert (
        pruned["catalog"].get("field_count") == 1000
        or pruned["catalog"].get("catalog_version") == "v1"
    )

    # Memory should also be summarized
    assert isinstance(pruned["research_memory"], dict)
    assert len(str(pruned["research_memory"])) < 5000


def test_ast_validator_rejects_ts_backfill_on_event_field():
    """Verify that StrictAstPreflightValidator rejects ts_backfill on event fields."""
    base_cat = default_catalog()
    catalog = BrainCatalog(
        catalog_version="test-cat",
        fields=[
            CatalogField(
                name="fnd6_cptnewqeventv110_epsf12",
                category="Fundamental",
                description="Event data",
                data_type="vector",
                is_event=False,  # notice named 'event' in name
            ),
            CatalogField(
                name="actual_eps_value",
                category="News",
                description="News event eps",
                data_type="vector",
                is_event=True,  # explicitly is_event=True
            ),
            CatalogField(
                name="ebitda",
                category="Fundamental",
                description="Ebitda matrix",
                data_type="matrix",
                is_event=False,
            ),
        ],
        operators=base_cat.operators,
    )
    validator = StrictAstPreflightValidator(catalog)

    # 1. Applying ts_backfill on explicit event field
    is_valid, errors = validator.validate_expression(
        "ts_backfill(actual_eps_value, 60)"
    )
    assert is_valid is False
    assert any(
        "event" in err.lower() and "ts_backfill" in err.lower() for err in errors
    )

    # 2. Applying ts_backfill on field with event in name / vector event
    is_valid2, errors2 = validator.validate_expression(
        "ts_backfill(fnd6_cptnewqeventv110_epsf12, 60)"
    )
    assert is_valid2 is False
    assert any(
        "event" in err.lower() and "ts_backfill" in err.lower() for err in errors2
    )

    # 3. Applying ts_backfill on normal fundamental matrix is valid
    is_valid3, errors3 = validator.validate_expression("ts_backfill(ebitda, 60)")
    assert is_valid3 is True
    assert errors3 == []


def test_optimize_agent_registers_evaluated_candidate_and_experiment():
    """Verify that _optimize_agent marks improved candidate EVALUATED and adds to experiments."""
    from unittest.mock import MagicMock

    from brain_research.domain.models import CandidateExperiment
    from brain_research.domain.models_execution import (
        EvaluationDecision,
        SimulationResult,
    )
    from brain_research.domain.run_state import GraphStateModel

    initial_candidate = AlphaCandidate(
        candidate_id="cand-base",
        expression="rank(close)",
        fingerprint="fp-base",
        status=CandidateStatus.EVALUATED,
    )
    initial_sim = SimulationResult(
        candidate_id="cand-base",
        operation_key="op-1",
        execution_mode="SIMULATED",
        status="SUCCEEDED",
        metrics={"pnl": 5000000.0, "sharpe": 1.5, "fitness": 1.2, "turnover": 0.2},
    )
    initial_eval = EvaluationDecision(
        candidate_id="cand-base",
        policy_version="v1",
        passed=True,
        scorecard={"pnl": 5000000.0, "sharpe": 1.5, "fitness": 1.2},
        rejection_reasons=[],
    )
    best_candidate = AlphaCandidate(
        candidate_id="cand-base-opt-s1",
        expression="rank(ts_decay_linear(close, 5))",
        fingerprint="fp-opt",
        status=CandidateStatus.STATIC_VALID,
    )
    best_sim = SimulationResult(
        candidate_id="cand-base-opt-s1",
        operation_key="op-opt-1",
        execution_mode="SIMULATED",
        status="SUCCEEDED",
        metrics={"pnl": 7000000.0, "sharpe": 2.0, "fitness": 1.5, "turnover": 0.25},
    )
    best_eval = EvaluationDecision(
        candidate_id="cand-base-opt-s1",
        policy_version="v1",
        passed=True,
        scorecard={"pnl": 7000000.0, "sharpe": 2.0, "fitness": 1.5},
        rejection_reasons=[],
    )

    mock_engine = MagicMock()
    mock_engine.optimize.return_value = OptimizationResult(
        improved=True,
        initial_score=1.5,
        best_score=2.0,
        initial_metrics={"sharpe": 1.5},
        best_metrics={"sharpe": 2.0},
        initial_candidate=initial_candidate,
        best_candidate=best_candidate,
        best_simulation=best_sim,
        best_evaluation=best_eval,
        iterations_run=1,
        simulations_run=2,
    )

    state_model = GraphStateModel(
        run_id="run-opt-test",
        iteration_id="iteration-1",
        candidate=initial_candidate,
        simulation=initial_sim,
        evaluation=initial_eval,
        experiments=[
            CandidateExperiment(
                candidate=initial_candidate,
                simulation=initial_sim,
                evaluation=initial_eval,
            )
        ],
    )
    node_fn = _optimize_agent(
        browser=MagicMock(),
        optimizer_engine=mock_engine,
        catalog=default_catalog(),
    )
    res_state = node_fn(state_model.to_state())

    # Candidate should be updated to EVALUATED
    assert res_state["candidate"]["status"] == CandidateStatus.EVALUATED.value
    assert res_state["candidate"]["candidate_id"] == "cand-base-opt-s1"

    # experiments list should contain the new experiment
    exps = res_state.get("experiments", [])
    assert len(exps) == 2
    assert exps[1]["candidate"]["candidate_id"] == "cand-base-opt-s1"
    assert exps[1]["evaluation"]["passed"] is True


def test_hypothesis_agent_deduplicates_existing_statements():
    """Verify that _hypothesis_agent avoids reusing an identical statement from current.hypotheses."""
    from brain_research.domain.models_research import (
        HypothesisStatus,
        ResearchHypothesis,
        ResearchPacket,
    )
    from brain_research.graph.nodes.hypothesis_nodes import _hypothesis_agent

    existing_statement = "Equities with high momentum experience mean reversion."
    existing_hyp = ResearchHypothesis(
        hypothesis_id="hyp-1",
        statement=existing_statement,
        status=HypothesisStatus.ACTIVE,
    )
    from datetime import datetime, timezone

    from brain_research.domain.models_research import ResearchClaim

    packet = ResearchPacket(
        packet_id="pkt-1",
        source_manifest=["source-1"],
        claims=[
            ResearchClaim(
                claim_id="clm-1",
                text="Reversion claim on cross-sectional liquidity and price returns.",
                source_ids=["source-1"],
                as_of=datetime.now(timezone.utc),
                leakage_checked=True,
            )
        ],
        hypothesis=existing_statement,
        created_at=datetime.now(timezone.utc),
    )
    state: dict[str, Any] = {
        "run_id": "run-hyp-test",
        "iteration_id": "iteration-2",
        "research_packet": packet.model_dump(mode="json"),
        "hypotheses": [existing_hyp.model_dump(mode="json")],
        "current_hypothesis": None,
        "hypothesis_queue": [],
        "research_decision": "NEW_HYPOTHESIS",
        "workflow_mode": "autonomous",
        "simulation_settings": {"universe": "TOP3000", "region": "USA"},
    }

    res_state = _hypothesis_agent(state)
    accepted_hyp = res_state.get("current_hypothesis", {})
    accepted_stmt = accepted_hyp.get("statement", "")

    # Statement should NOT be the exact duplicate of existing_statement
    assert accepted_stmt != existing_statement
    assert len(accepted_stmt) > 20
