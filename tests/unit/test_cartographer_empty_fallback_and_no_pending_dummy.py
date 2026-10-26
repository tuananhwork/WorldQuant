"""Unit tests verifying cartographer fallback when LLM returns empty fields and suppression of PENDING_GENERATION dummy string (ADR-209)."""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest

from brain_research.domain.models import AlphaCandidate
from brain_research.domain.models_core import CandidateStatus
from brain_research.graph.nodes.expression_nodes import _static_validate
from brain_research.graph.nodes.persistence_nodes import _route_after_expression
from brain_research.llm_contracts.cartography.schemas import (
    CartographyInput,
)
from brain_research.llm_contracts.cartography.task import DataCartographyTask


def test_cartography_task_invokes_fallback_when_llm_returns_empty_fields() -> None:
    """When LLM returns an empty contract with no fields, task must invoke fallback_synthesis."""
    task = DataCartographyTask(tools=[])
    mock_client = MagicMock()

    # LLM chat turn returns nothing, complete_json fails due to empty fields min_length
    mock_client.chat_turn.return_value = MagicMock(tool_calls=[], content="")
    mock_client.complete_json.side_effect = ValueError(
        "final_selected_fields must have at least 1 item"
    )

    payload = CartographyInput(
        hypothesis_statement="Test momentum reversal hypothesis",
        target_concepts=["volume", "price_momentum"],
    )

    with pytest.raises(RuntimeError, match="exhausted structured synthesis"):
        task.execute(mock_client, payload)


def test_route_after_expression_routes_pending_generation_to_persist_memory() -> None:
    """A candidate with expression PENDING_GENERATION must route directly to persist_memory, not static_validate."""
    state = {
        "run_id": "run-test-123",
        "status": "RUNNING",
        "candidate": {
            "candidate_id": "candidate-pending-1234",
            "expression": "PENDING_GENERATION",
            "status": "BLOCKED",
            "fingerprint": "pending-1234",
        },
    }
    route = _route_after_expression(state)
    assert route == "persist_memory"


def test_static_validate_skips_pending_generation_expression() -> None:
    """static_validate must not attempt AST parsing or emit 'field is not in catalog: PENDING_GENERATION'."""
    cand = AlphaCandidate(
        candidate_id="candidate-pending-1234",
        expression="PENDING_GENERATION",
        status=CandidateStatus.BLOCKED,
        fingerprint="pending-1234",
    )
    state = {
        "run_id": "run-test-123",
        "status": "RUNNING",
        "candidate": cand.model_dump(mode="json"),
        "candidate_batch": [],
        "candidate_queue": [],
    }
    result = _static_validate(state)
    assert result.get("static_validation_failed") is True
    # Must NOT report "field is not in catalog: PENDING_GENERATION"
    events = result.get("audit_events", [])
    for ev in events:
        if isinstance(ev, dict) and ev.get("event_type") == "STATIC_VALIDATION_FAILED":
            errors = ev.get("payload", {}).get("errors", [])
            assert not any("PENDING_GENERATION" in err for err in errors)
