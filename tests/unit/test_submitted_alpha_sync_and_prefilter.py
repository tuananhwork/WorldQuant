"""Unit tests for SubmittedAlphaSyncService, schema updates, offline prefilter, and memory enrichment."""

import pytest
from sqlalchemy import create_engine

from brain_research.domain.memory import ResearchMemory
from brain_research.domain.models_core import SubmissionStatus
from brain_research.domain.models_execution import SubmissionRecord
from brain_research.persistence.models import Base


@pytest.fixture
def memory_db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    return engine


def test_research_memory_hydrate_submitted_alphas():
    memory = ResearchMemory()
    alphas = [
        SubmissionRecord(
            operation_key="k1",
            candidate_id="c1",
            candidate_fingerprint="fp1",
            request_hash="h1",
            status=SubmissionStatus.SUCCEEDED,
            alpha_id="A1",
            stage="OS",
            sharpe=1.85,
            fitness=1.45,
            expression="group_neutralize(rank(close), subindustry)",
            self_correlation=0.65,
        ),
        SubmissionRecord(
            operation_key="k2",
            candidate_id="c2",
            candidate_fingerprint="fp2",
            request_hash="h2",
            status=SubmissionStatus.SUCCEEDED,
            alpha_id="A2",
            stage="OS",
            sharpe=1.65,
            fitness=1.20,
            expression="group_neutralize(rank(volume), subindustry)",
            self_correlation=0.55,
        ),
    ]

    count = memory.hydrate_from_submitted_alphas(alphas)
    assert count == 2
    assert len(memory.known_correlations) == 2
    assert len(memory.promising_alphas) == 0  # isolated from crossover pool
    assert len(memory.findings) == 2

    # Check that findings contain OS alpha evidence
    assert "A1" in memory.findings[0].conclusion
    assert memory.findings[0].confidence == 0.95


def test_browser_submit_blocks_when_decorrelation_fails():
    """Verify _browser_submit rejects submission with CORRELATED_SUBMITTED_PORTFOLIO when decorrelation precheck fails."""
    from unittest.mock import MagicMock

    from brain_research.adapters.browser import InMemorySubmissionStore
    from brain_research.domain.alpha import ExpressionCompiler, default_catalog
    from brain_research.domain.models_core import (
        ExecutionMode,
        ExternalOperationStatus,
        PolicySnapshot,
        RunStatus,
    )
    from brain_research.domain.models_execution import (
        SimulationResult,
        SubmissionRequest,
    )
    from brain_research.domain.run_state import GraphStateModel, initial_state
    from brain_research.graph.nodes.decision_promotion import _browser_submit

    store = InMemorySubmissionStore()
    mock_browser = MagicMock()
    # Mock known submitted alphas sharing data fields: close, volume
    mock_browser.get_known_submitted_alphas.return_value = [
        {"alpha_id": "OS_1", "fields": ["close", "volume"]}
    ]

    req = SubmissionRequest(
        operation_key="op-decorr-fail",
        candidate_id="cand-decorr-fail",
        candidate_fingerprint="fp-decorr-fail",
        policy_version="v1",
        evidence_refs=["sim-1"],
        autonomous_submit_enabled=True,
        expression="ts_decay_linear(divide(close, volume), 5)",
        alpha_id="alpha-decorr-fail",
    )

    compiler = ExpressionCompiler(default_catalog())
    cand = compiler.compile(candidate_id="cand-decorr-fail", expression=req.expression)
    state = initial_state(
        run_id="run-decorr-fail",
        candidate=cand,
        policy=PolicySnapshot(
            version="v1", autonomous_submit_enabled=True, submit_contract_verified=True
        ),
    )
    model = GraphStateModel.from_state(state)
    model.submission_request = req
    model.simulation = SimulationResult(
        operation_key="sim-1",
        candidate_id="cand-decorr-fail",
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.REAL,
        metrics={"sharpe": 1.5},
        evidence_refs=["evidence-1"],
    )

    submit_node = _browser_submit(mock_browser, store)
    out_state = submit_node(model.to_state())
    out_model = GraphStateModel.from_state({**model.to_state(), **out_state})

    assert out_model.status == RunStatus.FAILED
    event_types = [e.event_type for e in out_model.audit_events]
    assert "SUBMISSION_PREFLIGHT_REJECTED" in event_types
    rej_event = next(
        e
        for e in out_model.audit_events
        if e.event_type == "SUBMISSION_PREFLIGHT_REJECTED"
    )
    assert rej_event.payload.get("reason") == "CORRELATED_SUBMITTED_PORTFOLIO"
