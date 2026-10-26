"""Unit tests for the relational data model metadata."""

from __future__ import annotations

from sqlalchemy import create_engine, inspect

from brain_research.adapters.browser import FixtureBrowserAdapter
from brain_research.application.submission import SubmissionService
from brain_research.domain.models_execution import SubmissionRequest
from brain_research.persistence.models import Base
from brain_research.persistence.submissions import SqlAlchemySubmissionStore


def test_data_model_creates_expected_tables_and_constraints():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)

    table_names = set(inspect(engine).get_table_names())
    assert table_names == {
        "runs",
        "iterations",
        "research_packets",
        "candidates",
        "simulations",
        "evaluations",
        "submission_operations",
        "audit_events",
        "quota_counters",
        "run_leases",
        "research_hypotheses",
        "research_findings",
        "experiments",
        "experiment_ledger",
        "known_correlations",
        "known_os_daily_pnl",
        "research_memory_snapshots",
    }

    unique_constraints = inspect(engine).get_unique_constraints("candidates")
    assert any(
        constraint["name"] == "uq_candidate_run_fingerprint"
        for constraint in unique_constraints
    )
    engine.dispose()


def test_default_simulation_settings_contains_decay():
    from brain_research.domain.models_core import DEFAULT_SIMULATION_SETTINGS

    assert DEFAULT_SIMULATION_SETTINGS.get("decay") == "10"


def test_sqlalchemy_submission_store_is_durable_and_idempotent():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    browser = FixtureBrowserAdapter()
    service = SubmissionService(SqlAlchemySubmissionStore(engine), browser)
    request = SubmissionRequest(
        operation_key="durable-operation",
        candidate_id="candidate-fixture",
        candidate_fingerprint="fixture-fingerprint",
        policy_version="policy-fixture",
        evidence_refs=["fixture://evidence"],
        autonomous_submit_enabled=True,
    )

    first = service.submit(request)
    second = service.submit(request)

    assert first == second
    assert browser.submit_calls == 1
    engine.dispose()
