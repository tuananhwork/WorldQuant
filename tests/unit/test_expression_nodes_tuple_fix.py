"""Unit test verifying tuple handling in expression_nodes req_fields_set calculation."""

from unittest.mock import MagicMock, patch

from brain_research.domain.models import CanonicalHypothesisCard
from brain_research.graph.nodes.expression_nodes import _expression_agent
from brain_research.graph.state import GraphStateModel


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

    with patch("brain_research.graph.nodes.expression_nodes.FieldIntentMapper._authoritative_regular_candidates", return_value=[tuple_cand]):
        node_fn = _expression_agent(generator=None)
        res_state = node_fn(state.to_state())
        assert res_state is not None
