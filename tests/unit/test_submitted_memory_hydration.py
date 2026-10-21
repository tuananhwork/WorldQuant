"""Unit tests verifying submitted alpha hydration into ResearchMemory and exact correlation detection."""

from datetime import datetime, timezone

import pytest
from sqlalchemy import create_engine

from brain_research.domain.memory import (
    ContextualPattern,
    FactorCartography,
    ResearchMemory,
)
from brain_research.domain.models import SubmissionRecord, SubmissionStatus
from brain_research.persistence.models import Base
from brain_research.persistence.submissions import SqlAlchemySubmissionStore


@pytest.fixture
def memory_db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    return engine


def test_hydrate_from_submitted_alphas_28_records(memory_db):
    """Verify that when 28 submitted alphas exist in DB, hydrating memory populates

    known_correlations, promising_alphas, and findings, and exact match returns (True, 1.0, ...).
    """
    store = SqlAlchemySubmissionStore(memory_db)

    # Populate 28 submitted alphas with varied self_correlations (some below 0.70 threshold)
    submitted_exprs = []
    for i in range(28):
        expr = f"group_neutralize(ts_decay_linear(rank(close), {i + 2}), subindustry)"
        submitted_exprs.append(expr)
        rec = SubmissionRecord(
            operation_key=f"op-sub-{i}",
            candidate_id=f"cand-{i}",
            candidate_fingerprint=f"fp-sub-{i}",
            request_hash=f"req-{i}",
            status=SubmissionStatus.SUCCEEDED,
            alpha_id=f"alpha_id_{i}",
            stage="OS",
            sharpe=1.5 + i * 0.02,
            fitness=1.1 + i * 0.01,
            turnover=0.08,
            returns=0.06,
            expression=expr,
            self_correlation=0.55
            + (i % 15) * 0.01,  # Ranges 0.55 to 0.69 (all < 0.70!)
            checks=[{"name": "LOW_SHARPE", "result": "PASS"}],
            date_submitted=datetime.now(timezone.utc),
        )
        store.upsert_submitted_alpha(rec)

    submitted_list = store.list_submitted()
    assert len(submitted_list) == 28

    # Hydrate an initially empty ResearchMemory
    memory = ResearchMemory()
    hydrated_count = memory.hydrate_from_submitted_alphas(submitted_list)
    assert hydrated_count == 28

    # Verify memory structures populated: known_correlations, submitted_alphas and findings hydrated,
    # but promising_alphas MUST NOT be polluted by submitted alphas (crossover isolation)
    assert len(memory.known_correlations) == 28
    assert len(memory.submitted_alphas) == 28
    assert len(memory.promising_alphas) == 0
    assert len(memory.findings) == 28
    assert memory.submitted_alphas[0]["fields"] == ["close"]
    for f in memory.findings:
        assert "Structural archetype:" not in f.conclusion
        assert "Portfolio saturated benchmark; avoid syntax duplication" in f.conclusion

    # Verify that calling is_known_correlated on ANY of the 28 expressions returns (True, 1.0, alpha_id)
    for i, expr in enumerate(submitted_exprs):
        is_corr, max_corr, corr_id = memory.is_known_correlated(expr, threshold=0.70)
        assert is_corr is True, f"Failed for expr {i}: {expr}"
        assert max_corr == 1.0, f"Expected 1.0 for identity match, got {max_corr}"
        assert corr_id == f"alpha_id_{i}"

    # Verify that a completely distinct expression returns (False, None, None)
    distinct_expr = "ts_sum(open, 10)"
    is_corr, max_corr, corr_id = memory.is_known_correlated(
        distinct_expr, threshold=0.70
    )
    assert is_corr is False
    assert max_corr is None
    assert corr_id is None


def test_exact_match_returns_one_even_with_low_stored_correlation():
    """Verify that an exact expression match returns (True, 1.0, corr_id)

    even if max_correlation was recorded as low (e.g. 0.50).
    """
    memory = ResearchMemory()
    expr = "rank(close)"
    memory.record_actual_correlation(
        expression=expr,
        max_correlation=0.50,
        correlated_alpha_id="alpha_low_corr",
    )

    # With threshold = 0.70, old code failed because 0.50 < 0.70.
    # Fixed code recognizes identity match and returns (True, 1.0, "alpha_low_corr").
    is_corr, max_corr, corr_id = memory.is_known_correlated(expr, threshold=0.70)
    assert is_corr is True
    assert max_corr == 1.0
    assert corr_id == "alpha_low_corr"


def test_ast_normalized_exact_match():
    """Verify that normalized expressions match as identity."""
    memory = ResearchMemory()
    expr = "group_neutralize(ts_decay_linear(rank(close), 5), subindustry)"
    memory.record_actual_correlation(
        expression=expr,
        max_correlation=0.65,
        correlated_alpha_id="alpha_norm_test",
    )

    # Query with whitespace differences that normalize to the same AST
    query_expr = (
        "  group_neutralize( ts_decay_linear( rank( close ) , 5 ) , subindustry ) "
    )
    is_corr, max_corr, corr_id = memory.is_known_correlated(query_expr, threshold=0.70)
    assert is_corr is True
    assert max_corr == 1.0
    assert corr_id == "alpha_norm_test"


def test_memory_data_retention_alongside_hydration(memory_db):
    """Verify that cartography, contextual_patterns, and promising_alphas from memory_data

    are preserved alongside submitted alpha hydration.
    """
    store = SqlAlchemySubmissionStore(memory_db)
    expr = "group_neutralize(rank(volume), subindustry)"
    store.upsert_submitted_alpha(
        SubmissionRecord(
            operation_key="sub-ret-1",
            candidate_id="cand-ret-1",
            candidate_fingerprint="fp-ret-1",
            request_hash="req-ret-1",
            status=SubmissionStatus.SUCCEEDED,
            stage="OS",
            alpha_id="os_alpha_ret",
            expression=expr,
            sharpe=1.8,
            fitness=1.3,
            date_submitted=datetime.now(timezone.utc),
        )
    )

    pattern = ContextualPattern(
        pattern_id="pat-1",
        pattern_text="decay after rank",
        category="MOMENTUM",
        success_count=3,
        fail_count=1,
    )
    cartography = FactorCartography()

    memory = ResearchMemory(
        contextual_patterns=[pattern],
        cartography=cartography,
        promising_alphas=["prior_alpha_expr"],
    )

    memory.hydrate_from_submitted_alphas(store.list_submitted())

    assert len(memory.contextual_patterns) == 1
    assert memory.contextual_patterns[0].pattern_text == "decay after rank"
    assert "prior_alpha_expr" in memory.promising_alphas
    assert expr not in memory.promising_alphas
    assert len(memory.known_correlations) == 1
    assert memory.known_correlations[0]["correlated_alpha_id"] == "os_alpha_ret"


def test_service_run_once_hydrates_submitted_alphas(tmp_path, monkeypatch):
    """Verify that AutonomousRunService._run_once hydrates submitted alphas into

    research_memory before workflow graph invocation, retaining memory structures.
    """
    from brain_research.application.service import AutonomousRunService
    from brain_research.config import Settings
    from brain_research.domain.models import RunStatus

    service = AutonomousRunService(
        Settings(database_url=f"sqlite:///{tmp_path / 'service_test.db'}")
    )

    # Pre-seed a submitted alpha into the submission store
    store = SqlAlchemySubmissionStore(service.engine)
    test_expr = "group_neutralize(ts_decay_linear(rank(open), 5), subindustry)"
    store.upsert_submitted_alpha(
        SubmissionRecord(
            operation_key="op-service-test-1",
            candidate_id="cand-svc-1",
            candidate_fingerprint="fp-svc-1",
            request_hash="req-svc-1",
            status=SubmissionStatus.SUCCEEDED,
            stage="OS",
            alpha_id="alpha_svc_1",
            expression=test_expr,
            sharpe=1.95,
            fitness=1.45,
            self_correlation=0.61,
            date_submitted=datetime.now(timezone.utc),
        )
    )

    captured_state = {}
    captured_store = {}

    def fake_build_autonomous_workflow(*args, **kwargs):
        captured_store["submission_store"] = kwargs.get("submission_store")

        class FakeGraph:
            def invoke(self, state, config):
                captured_state.update(state)
                return {
                    "run_id": state.get("run_id"),
                    "status": RunStatus.COMPLETED,
                    "current_node": "done",
                }

        return FakeGraph()

    monkeypatch.setattr(
        "brain_research.application.service.build_autonomous_workflow",
        fake_build_autonomous_workflow,
    )
    monkeypatch.setattr(
        AutonomousRunService,
        "_build_research_packet",
        lambda self, uris: None,
    )

    try:
        service.run_once(run_id="test-hydration-run")
    finally:
        service.close()

    assert captured_store.get("submission_store") is not None
    res_mem = captured_state.get("research_memory")
    assert res_mem is not None
    assert test_expr not in res_mem.get("promising_alphas", [])

    # Verify known_correlations has the submitted alpha with 1.0 max_correlation
    corrs = res_mem.get("known_correlations", [])
    assert len(corrs) >= 1
    matched = [c for c in corrs if c.get("expression") == test_expr]
    assert len(matched) == 1
    assert matched[0]["max_correlation"] == 1.0
    assert matched[0]["correlated_alpha_id"] == "alpha_svc_1"


def test_list_submitted_hydrates_known_os_daily_pnl(memory_db):
    """Verify that list_submitted includes records from known_os_daily_pnl alongside submission_operations."""
    from sqlalchemy.orm import Session

    from brain_research.persistence.models import (
        KnownOsDailyPnlRecord,
        SubmissionOperationRecord,
    )

    # 1. Insert 1 record into submission_operations
    with Session(memory_db) as session, session.begin():
        session.add(
            SubmissionOperationRecord(
                operation_key="op-sub-local-1",
                candidate_id="cand-local-1",
                candidate_fingerprint="fp-local-1",
                request_hash="req-local-1",
                status="SUCCEEDED",
                alpha_id="alpha_local_1",
                expression="rank(close)",
                created_at=datetime.now(timezone.utc),
                updated_at=datetime.now(timezone.utc),
            )
        )
        # 2. Insert 2 records into known_os_daily_pnl (one unique, one sharing alpha_id)
        now = datetime.now(timezone.utc)
        session.add(
            KnownOsDailyPnlRecord(
                alpha_id="alpha_local_1",  # duplicate, should be deduplicated
                expression="rank(close)",
                sharpe=1.8,
                fitness=1.2,
                daily_pnl_json={"2026-01-01": 100.0, "2026-01-02": 150.0},
                updated_at=now,
            )
        )
        session.add(
            KnownOsDailyPnlRecord(
                alpha_id="alpha_os_synced_2",
                expression="group_neutralize(rank(volume), subindustry)",
                sharpe=2.1,
                fitness=1.5,
                turnover=0.15,
                returns=0.08,
                region="USA",
                universe="TOP3000",
                daily_pnl_json={"2026-01-01": 200.0, "2026-01-02": 250.0},
                updated_at=now,
            )
        )

    store = SqlAlchemySubmissionStore(memory_db)
    submitted_list = store.list_submitted()

    # Should have exactly 2 records (alpha_local_1 and alpha_os_synced_2)
    assert len(submitted_list) == 2
    aids = {r.alpha_id for r in submitted_list}
    assert "alpha_local_1" in aids
    assert "alpha_os_synced_2" in aids

    os_rec = next(r for r in submitted_list if r.alpha_id == "alpha_os_synced_2")
    assert os_rec.expression == "group_neutralize(rank(volume), subindustry)"
    assert os_rec.sharpe == 2.1
    assert os_rec.stage == "OS"
    assert os_rec.status == SubmissionStatus.SUCCEEDED
    assert len(os_rec.pnl_series) == 2
