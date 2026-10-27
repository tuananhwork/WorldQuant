"""Unit test verifying tuple handling in expression_nodes req_fields_set calculation."""

from unittest.mock import MagicMock, patch

from brain_research.domain.models_research import CanonicalHypothesisCard
from brain_research.domain.run_state import GraphStateModel
from brain_research.graph.nodes.expression_nodes import _expression_agent


def test_expression_nodes_tuple_handling_with_nonempty_auth_cands():
    card = CanonicalHypothesisCard(
        hypothesis_id="hyp-test-123",
        lineage_id="lin-test-123",
        statement="Analyst estimates drift test statement",
        required_intents=["analyst_estimates"],
        target_categories=["analyst"],
    )

    state = GraphStateModel(
        run_id="run-test-123",
        hypothesis_card=card,
        excluded_field_names=["volume", "returns"],
        candidate_batch=[],
        candidate_queue=[],
        workflow_mode="autonomous",
    )

    mock_field = MagicMock()
    mock_field.name = "anl4_eps"
    mock_field.field_name = "anl4_eps"
    mock_field.category = "analyst"
    mock_field.data_type = "matrix"
    mock_field.unit = "dimensionless"
    mock_field.is_event = False
    mock_field.supported_horizons = [1, 5]
    mock_field.delay = 1
    mock_field.coverage = 0.9
    mock_field.recommended_operators = ["ts_zscore"]
    mock_field.metadata_status = "VERIFIED"

    tuple_cand = (mock_field, "DIRECT", 1.0, "match rationale")

    with patch(
        "brain_research.application.pipeline_contracts.FieldIntentMapper._authoritative_regular_candidates",
        return_value=[tuple_cand],
    ):
        node_fn = _expression_agent(generator=None)
        res_state = node_fn(state.to_state())
        assert res_state is not None


def test_expression_agent_timeout_marks_failed_not_paused():
    """Verify ReadTimeout or LLM error marks FAILED with GENERATION_FAILED, never PAUSED."""
    from datetime import datetime, timezone

    from brain_research.domain.models_core import RunStatus
    from brain_research.domain.models_research import (
        ResearchClaim,
        ResearchHypothesis,
        ResearchPacket,
    )

    hyp = ResearchHypothesis(hypothesis_id="hyp-1", statement="momentum", title="mom")
    packet = ResearchPacket(
        packet_id="pkt-std-test",
        source_manifest=["manifest-std"],
        claims=[
            ResearchClaim(
                claim_id="claim-std-1",
                text="Firms with high momentum generate alpha.",
                source_ids=["src-std-1"],
                as_of=datetime.now(timezone.utc),
                leakage_checked=True,
            )
        ],
        hypothesis=hyp.statement,
        mechanism="momentum anomaly",
        formula_patterns=[],
        created_at=datetime.now(timezone.utc),
    )
    state = GraphStateModel(
        run_id="run-timeout-1",
        status=RunStatus.RUNNING,
        current_hypothesis=hyp,
        research_packet=packet,
        workflow_mode="directed",
    )
    mock_agent = MagicMock()
    mock_agent.generate.side_effect = Exception(
        "ReadTimeout: HTTP connection timed out after 120s"
    )

    node_fn = _expression_agent(generator=None, alpha_agent=mock_agent)
    res_state = node_fn(state.to_state())

    assert res_state["status"] == RunStatus.FAILED.value
    assert res_state["status"] != RunStatus.PAUSED.value
    audit_events = res_state.get("audit_events", [])
    assert any(e.get("event_type") == "GENERATION_FAILED" for e in audit_events)
