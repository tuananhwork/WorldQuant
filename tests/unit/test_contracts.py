"""Unit tests for schema-level safety invariants."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from brain_research.domain.models_core import PolicySnapshot, RunLimits
from brain_research.domain.models_execution import SimulationRequest, SubmissionRequest
from brain_research.graph.workflow_legacy_nodes import (
    _simulation_request_hash,
    _submission_operation_key,
)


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


def test_submission_operation_key_is_bounded_for_long_ids():
    key = _submission_operation_key("r" * 128, "i" * 128, "c" * 128)

    assert len(key) <= 256
    assert key.startswith("submit:")


def test_simulation_request_hash_is_stable_for_typed_intent():
    request = SimulationRequest(
        operation_key="run:simulation",
        candidate_id="candidate",
        expression="rank(close)",
        settings={"region": "USA"},
    )

    assert _simulation_request_hash(request) == _simulation_request_hash(request)
    assert len(_simulation_request_hash(request)) == 64
