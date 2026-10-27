"""Contract tests for immutable diagnostic lineage context."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from brain_research.domain.models import AlphaCandidate
from brain_research.domain.models_core import FailureContext
from brain_research.domain.models_execution import EvaluationDecision, SimulationResult
from brain_research.domain.models_research import ResearchClaim, ResearchPacket
from brain_research.domain.run_state import (
    GraphStateModel,
    initial_state,
    make_failure_context,
)


def test_failure_context_carries_lineage_diagnostics_and_is_immutable() -> None:
    context = FailureContext(
        candidate_id="candidate-1",
        hypothesis_id="hypothesis-1",
        plan_id="plan-1",
        evaluation_span_id="span-eval",
        rejection_span_id="span-reject",
        observed_metrics={"sharpe": 0.4},
        active_policy_thresholds={"sharpe": 0.8},
        signed_deltas={"sharpe": -0.4},
        quality_flags=("DEGRADED",),
        prior_feedback_available=True,
    )

    assert context.model_dump(mode="json")["candidate_id"] == "candidate-1"
    with pytest.raises((ValidationError, TypeError)):
        context.candidate_id = "other"  # type: ignore[misc]


def test_failure_context_is_optional_for_legacy_state_and_round_trips() -> None:
    state = initial_state(
        run_id="run-context",
        candidate=AlphaCandidate(
            candidate_id="candidate-2", expression="x", fingerprint="fingerprint"
        ),
    )
    state["failure_context"] = FailureContext(
        candidate_id="candidate-2", observed_metrics={"turnover": 0.2}
    ).model_dump(mode="json")

    restored = GraphStateModel.from_state(state)
    assert restored.failure_context is not None
    assert restored.failure_context.candidate_id == "candidate-2"


def test_failure_context_flows_through_pipeline_contracts() -> None:
    context = FailureContext(
        candidate_id="candidate", hypothesis_id="hypothesis", plan_id="plan"
    )
    packet = ResearchPacket(
        packet_id="packet",
        source_manifest=["source"],
        claims=[
            ResearchClaim(
                claim_id="claim",
                text="text",
                source_ids=["source"],
                as_of="2026-01-01T00:00:00Z",
                leakage_checked=True,
            )
        ],
        hypothesis="h",
        created_at="2026-01-01T00:00:00Z",
        failure_context=context,
    )
    simulation = SimulationResult(
        operation_key="op",
        candidate_id="candidate",
        status="FAILED",
        execution_mode="SIMULATED",
        failure_context=context,
    )
    evaluation = EvaluationDecision(
        candidate_id="candidate",
        policy_version="policy",
        passed=False,
        failure_context=context,
    )
    assert (
        packet.failure_context
        == simulation.failure_context
        == evaluation.failure_context
    )


def test_make_failure_context_bounds_long_failure_code() -> None:
    state = GraphStateModel(run_id="run-context")
    long_detail = "browser error: " + "x" * 500

    context = make_failure_context(state, long_detail)

    assert context.failure_code is not None
    assert len(context.failure_code) == 128
    assert context.failure_code.startswith("browser error: ")
    assert context.failure_code.endswith("...[truncated]")


def test_failure_context_rejects_unknown_fields() -> None:
    with pytest.raises(ValidationError):
        FailureContext(candidate_id="candidate", unsupported=True)  # type: ignore[call-arg]
