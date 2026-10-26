"""Acceptance: the same submission intent causes one browser write only."""

from __future__ import annotations

from brain_research.adapters.browser import (
    FixtureBrowserAdapter,
    InMemorySubmissionStore,
)
from brain_research.application.submission import SubmissionService
from brain_research.domain.models_execution import SubmissionRequest


def test_duplicate_submission_is_deduplicated(successful_submission):
    browser = FixtureBrowserAdapter(submit_result=successful_submission)
    store = InMemorySubmissionStore()
    service = SubmissionService(store, browser)
    request = SubmissionRequest(
        operation_key=successful_submission.operation_key,
        candidate_id=successful_submission.candidate_id,
        candidate_fingerprint=successful_submission.candidate_fingerprint,
        policy_version="policy-fixture",
        evidence_refs=["fixture://simulation/sim-fixture-001"],
        autonomous_submit_enabled=True,
    )

    first = service.submit(request)
    second = service.submit(request)

    assert first.status == "SUCCEEDED"
    assert second == first
    assert browser.submit_calls == 1
    assert store.get(request.operation_key) == first


def test_unknown_submission_is_not_retried():
    browser = FixtureBrowserAdapter(submit_timeout=True)
    store = InMemorySubmissionStore()
    service = SubmissionService(store, browser)
    request = SubmissionRequest(
        operation_key="unknown-submit-operation",
        candidate_id="candidate-fixture",
        candidate_fingerprint="fixture-fingerprint",
        policy_version="policy-fixture",
        evidence_refs=["fixture://simulation/sim-fixture-001"],
        autonomous_submit_enabled=True,
    )

    first = service.submit(request)
    second = service.submit(request)

    assert first.status == "UNKNOWN_EXTERNAL_RESULT"
    assert second == first
    assert browser.submit_calls == 1
