"""Unit tests for SubmittedAlphaSyncService, schema updates, offline prefilter, and memory enrichment."""

import pytest
from sqlalchemy import create_engine

from brain_research.application.portfolio import PortfolioIntelligence
from brain_research.domain.memory import ResearchMemory
from brain_research.domain.models import SubmissionRecord, SubmissionStatus
from brain_research.persistence.models import Base
from brain_research.persistence.submissions import SqlAlchemySubmissionStore


@pytest.fixture
def memory_db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    return engine


def test_submission_store_crud_and_fields(memory_db):
    store = SqlAlchemySubmissionStore(memory_db)
    rec = SubmissionRecord(
        operation_key="test-sub-1",
        candidate_id="cand-1",
        candidate_fingerprint="fp1",
        request_hash="hash1",
        status=SubmissionStatus.SUCCEEDED,
        alpha_id="alpha_1",
        stage="OS",
        sharpe=1.75,
        fitness=1.35,
        turnover=0.06,
        returns=0.07,
        expression="rank(volume)",
        checks=[{"name": "LOW_SHARPE", "result": "PASS"}],
        self_correlation=0.62,
        settings={"universe": "TOP3000"},
        raw_payload={"status": "ACTIVE"},
    )
    saved = store.upsert_submitted_alpha(rec)
    assert saved.operation_key == "test-sub-1"
    assert saved.alpha_id == "alpha_1"
    assert saved.sharpe == 1.75
    assert saved.self_correlation == 0.62
    assert len(saved.checks) == 1
    assert saved.settings.get("universe") == "TOP3000"

    fetched = store.get_by_alpha_id("alpha_1")
    assert fetched is not None
    assert fetched.expression == "rank(volume)"
    assert fetched.checks[0]["name"] == "LOW_SHARPE"


def test_portfolio_intelligence_offline_prefilter(memory_db):
    store = SqlAlchemySubmissionStore(memory_db)
    # Store a known OS alpha
    os_expr = "group_neutralize(ts_decay_linear(multiply(group_rank(sales, subindustry), group_rank(volume, subindustry)), 10), subindustry)"
    store.upsert_submitted_alpha(
        SubmissionRecord(
            operation_key="os-alpha-1",
            candidate_id="os-cand-1",
            candidate_fingerprint="os_fp",
            request_hash="os_hash",
            status=SubmissionStatus.SUCCEEDED,
            alpha_id="OS_ALPHA_1",
            stage="OS",
            expression=os_expr,
        )
    )

    portfolio = PortfolioIntelligence()
    count = portfolio.hydrate_from_submission_store(store)
    assert count == 1

    # Candidate identical/similar to OS alpha
    similar_cand = "group_neutralize(ts_decay_linear(multiply(group_rank(sales, subindustry), group_rank(volume, subindustry)), 10), subindustry)"
    res_similar = portfolio.prefilter_candidate_offline(
        similar_cand, max_ast_similarity=0.70
    )
    assert res_similar.passed_fast_pass is False
    assert res_similar.max_ast_similarity >= 0.70
    assert res_similar.matched_alpha_id == "OS_ALPHA_1"

    # Candidate completely different
    novel_cand = "ts_decay_linear(divide(close, vwap), 5)"
    res_novel = portfolio.prefilter_candidate_offline(
        novel_cand, max_ast_similarity=0.70
    )
    assert res_novel.passed_fast_pass is True
    assert res_novel.max_ast_similarity < 0.70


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


def test_submitted_alpha_sync_foreign_key_integrity():
    """Verify SubmittedAlphaSyncService sets candidate_id=None so SQLite with FK ON does not crash."""
    from unittest.mock import MagicMock

    from sqlalchemy.exc import IntegrityError

    from brain_research.adapters.direct_api import BrainDirectApiAdapter
    from brain_research.application.sync import SubmittedAlphaSyncService
    from brain_research.persistence.runtime import enable_sqlite_foreign_keys

    # Engine with SQLite foreign keys ON
    engine = create_engine("sqlite:///:memory:")
    enable_sqlite_foreign_keys(engine)
    Base.metadata.create_all(engine)

    store = SqlAlchemySubmissionStore(engine)

    # Verify that a non-existent candidate_id indeed violates FK constraint when FK is ON
    with pytest.raises(IntegrityError):
        store.upsert_submitted_alpha(
            SubmissionRecord(
                operation_key="op-invalid-fk",
                candidate_id="cand-does-not-exist",
                candidate_fingerprint="fp-invalid",
                request_hash="hash-invalid",
                status=SubmissionStatus.SUCCEEDED,
                alpha_id="ALPHA_BAD",
            )
        )

    # Now test SubmittedAlphaSyncService with real FK enforcement active
    mock_adapter = MagicMock(spec=BrainDirectApiAdapter)
    mock_client = MagicMock()
    mock_adapter._client.return_value = mock_client
    mock_adapter._http_client = None
    mock_adapter.fetch_submitted_alphas.return_value = [
        {"id": "ALPHA_OS_999", "stage": "OS", "dateSubmitted": "2026-01-15T08:30:00"}
    ]
    mock_adapter._api_get.return_value = {
        "id": "ALPHA_OS_999",
        "stage": "OS",
        "regular": {"code": "rank(ts_mean(close, 20))"},
        "is": {
            "sharpe": 1.95,
            "fitness": 1.5,
            "turnover": 0.12,
            "returns": 0.08,
            "selfCorrelation": 0.45,
            "checks": [{"name": "SELF_CORRELATION", "result": "PASS"}],
        },
        "settings": {"universe": "TOP3000"},
        "dateSubmitted": "2026-01-15T08:30:00",
    }

    sync_service = SubmittedAlphaSyncService(
        direct_api_adapter=mock_adapter,
        submission_store=store,
    )
    records = sync_service.sync_submitted_alphas(delay_between_requests=0)

    assert len(records) == 1
    synced = records[0]
    assert synced.alpha_id == "ALPHA_OS_999"
    # Crucial assertion: candidate_id must be None to satisfy FK integrity
    assert synced.candidate_id is None
    assert synced.operation_key == "wqb-migrated-ALPHA_OS_999"

    # Verify retrieval from DB
    persisted = store.get_by_alpha_id("ALPHA_OS_999")
    assert persisted is not None
    assert persisted.candidate_id is None
    assert persisted.expression == "rank(ts_mean(close, 20))"
    assert persisted.sharpe == 1.95


def test_get_signal_correlation_memory_loads_pnl_series(memory_db):
    """Verify get_signal_correlation_memory reads pnl_series from SubmissionRecord."""
    store = SqlAlchemySubmissionStore(memory_db)
    pnl = [0.01, 0.02, -0.01, 0.03, 0.005]
    rec = SubmissionRecord(
        operation_key="op-pnl-1",
        candidate_id=None,
        candidate_fingerprint="fp-pnl-1",
        request_hash="req-pnl-1",
        status=SubmissionStatus.SUCCEEDED,
        alpha_id="alpha_pnl_1",
        stage="OS",
        expression="rank(close)",
        returns=0.08,  # scalar float
        pnl_series=pnl,  # list of floats
    )
    store.upsert_submitted_alpha(rec)
    mem = store.get_signal_correlation_memory()
    assert len(mem) == 1
    vec = mem.get_vector("alpha_pnl_1")
    assert vec is not None
    assert vec.returns_series == pnl


def test_in_memory_submission_store_get_signal_correlation_memory_loads_pnl_series():
    """Verify InMemorySubmissionStore.get_signal_correlation_memory reads pnl_series."""
    from brain_research.adapters.browser import InMemorySubmissionStore

    store = InMemorySubmissionStore()
    pnl = [0.05, -0.02, 0.03, 0.01]
    rec = SubmissionRecord(
        operation_key="op-mem-pnl",
        candidate_id=None,
        candidate_fingerprint="fp-mem-pnl",
        request_hash="req-mem-pnl",
        status=SubmissionStatus.SUCCEEDED,
        alpha_id="alpha_mem_pnl",
        stage="OS",
        expression="rank(open)",
        returns=0.12,
        pnl_series=pnl,
    )
    store.create_pending(rec)
    mem = store.get_signal_correlation_memory()
    assert len(mem) == 1
    vec = mem.get_vector("alpha_mem_pnl")
    assert vec is not None
    assert vec.returns_series == pnl


def test_promotion_agent_includes_submitted_alphas_from_store(memory_db):
    """Verify _promotion_agent populates existing_portfolio from submission_store."""
    from brain_research.domain.alpha import ExpressionCompiler, default_catalog
    from brain_research.domain.models import EvaluationDecision, PolicySnapshot
    from brain_research.graph.autonomous import _promotion_agent
    from brain_research.graph.state import GraphStateModel, initial_state

    store = SqlAlchemySubmissionStore(memory_db)
    submitted_expr = "group_neutralize(rank(close), subindustry)"
    store.upsert_submitted_alpha(
        SubmissionRecord(
            operation_key="op-promo-test",
            candidate_id=None,
            candidate_fingerprint="fp-promo",
            request_hash="req-promo",
            status=SubmissionStatus.SUCCEEDED,
            alpha_id="ALPHA_PROMO_1",
            stage="OS",
            expression=submitted_expr,
        )
    )

    compiler = ExpressionCompiler(default_catalog())
    cand = compiler.compile(candidate_id="cand-promo-test", expression=submitted_expr)
    state = initial_state(
        run_id="run-promo-test",
        candidate=cand,
        policy=PolicySnapshot(version="v1"),
    )
    model = GraphStateModel.from_state(state)
    model.evaluation = EvaluationDecision(
        candidate_id="cand-promo-test",
        policy_version="v1",
        passed=True,
        scorecard={"sharpe": 1.5, "fitness": 1.2, "turnover": 0.1},
    )

    promo_node = _promotion_agent(submission_store=store)
    out_state = promo_node(model.to_state())
    out_model = GraphStateModel.from_state({**model.to_state(), **out_state})

    # Candidate matches submitted alpha, so it should NOT be structurally novel
    port_assessment = out_model.portfolio_assessment
    assert port_assessment is not None
    assert port_assessment.is_structurally_novel is False


def test_browser_submit_blocks_when_decorrelation_fails():
    """Verify _browser_submit rejects submission with CORRELATED_SUBMITTED_PORTFOLIO when decorrelation precheck fails."""
    from unittest.mock import MagicMock

    from brain_research.adapters.browser import InMemorySubmissionStore
    from brain_research.domain.alpha import ExpressionCompiler, default_catalog
    from brain_research.domain.models import (
        ExecutionMode,
        ExternalOperationStatus,
        PolicySnapshot,
        RunStatus,
        SimulationResult,
        SubmissionRequest,
    )
    from brain_research.graph.autonomous import _browser_submit
    from brain_research.graph.state import GraphStateModel, initial_state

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
