"""Tests for bounded cross-run candidate-expression exclusions."""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from brain_research.application.service import AutonomousRunService
from brain_research.domain.models_core import RunStatus
from brain_research.persistence.models import CandidateRecord
from brain_research.persistence.runtime import DomainStateRepository
from brain_research.persistence.runtime_support import initialize_database


def _repository_with_candidates() -> DomainStateRepository:
    engine = create_engine("sqlite:///:memory:")
    initialize_database(engine)
    repository = DomainStateRepository(engine)
    for run_id in ("run-old", "run-new"):
        repository.save_state(
            run_id=run_id,
            iteration_id="iteration-1",
            policy_version="test-policy",
            status=RunStatus.COMPLETED_WITHOUT_SUBMISSION,
            state={},
        )

    with Session(engine) as session, session.begin():
        session.add_all(
            [
                CandidateRecord(
                    candidate_id="candidate-old",
                    run_id="run-old",
                    iteration_id="iteration-1",
                    expression="rank(old_field)",
                    fingerprint="fp-old",
                    status="STATIC_VALID",
                    lineage=[],
                    created_at=datetime(2026, 9, 13, 10, tzinfo=timezone.utc),
                ),
                CandidateRecord(
                    candidate_id="candidate-new",
                    run_id="run-new",
                    iteration_id="iteration-1",
                    expression="rank(new_field)",
                    fingerprint="fp-new",
                    status="STATIC_VALID",
                    lineage=[],
                    created_at=datetime(2026, 9, 13, 11, tzinfo=timezone.utc),
                ),
                CandidateRecord(
                    candidate_id="candidate-duplicate",
                    run_id="run-new",
                    iteration_id="iteration-1",
                    expression="rank(new_field)",
                    fingerprint="fp-new-duplicate",
                    status="DUPLICATE",
                    lineage=[],
                    created_at=datetime(2026, 9, 13, 12, tzinfo=timezone.utc),
                ),
            ]
        )
    return repository


def test_recent_candidate_expression_query_is_cross_run_newest_first_and_bounded() -> (
    None
):
    repository = _repository_with_candidates()

    expressions = repository.list_recent_candidate_expressions(limit=2)

    assert expressions == ["rank(new_field)"]
    assert repository.list_recent_candidate_expressions(limit=999) == [
        "rank(new_field)",
        "rank(old_field)",
    ]


def test_service_seeds_query_results_into_generation_exclusions() -> None:
    service = object.__new__(AutonomousRunService)
    service.repository = _repository_with_candidates()
    state: dict[str, object] = {"excluded_expressions": ["stale-local-value"]}

    service._seed_historical_excluded_expressions(state)

    assert state["excluded_expressions"] == [
        "rank(new_field)",
        "rank(old_field)",
    ]
