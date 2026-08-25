"""Unit tests for schema-level safety invariants."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from brain_research.domain.models import PolicySnapshot, RunLimits, SubmissionRequest


def test_limits_reject_unbounded_submission_budget():
    with pytest.raises(ValidationError):
        RunLimits(max_submissions=10_001)


def test_submission_contract_rejects_unknown_fields():
    with pytest.raises(ValidationError):
        SubmissionRequest(
            operation_key="operation",
            candidate_id="candidate",
            candidate_fingerprint="fingerprint",
            policy_version="policy",
            evidence_refs=["fixture://evidence"],
            unexpected_field="secret-like-data",
        )


def test_policy_defaults_to_safe_submission_mode():
    policy = PolicySnapshot(version="policy-fixture")
    assert policy.autonomous_submit_enabled is False
    assert policy.browser_automation_enabled is False
