"""Unit tests for adaptive deduplication feedback loop."""

from __future__ import annotations

from datetime import datetime, timezone
from unittest.mock import MagicMock

from brain_research.agents.alpha_agent import AlphaAgent
from brain_research.domain.models_core import CandidateStatus
from brain_research.domain.models_research import ResearchClaim, ResearchPacket
from brain_research.domain.run_state import GraphState, GraphStateModel
from brain_research.graph.nodes.expression_nodes import _dedupe


def test_graph_state_has_adaptive_dedup_fields() -> None:
    state = GraphStateModel(run_id="run-test")
    assert hasattr(state, "excluded_expressions")
    assert state.excluded_expressions == []
    assert hasattr(state, "dedup_consecutive_failures")
    assert state.dedup_consecutive_failures == 0
    assert hasattr(state, "dynamic_temperature")
    assert state.dynamic_temperature == 0.6


def test_dedupe_node_collects_excluded_expressions_and_scales_temperature() -> None:
    dup_check = MagicMock(return_value=True)  # Always duplicate
    node_fn = _dedupe(dup_check)

    initial_state: GraphState = {
        "run_id": "run-test-1",
        "candidate": {
            "candidate_id": "cand-1",
            "expression": "ts_decay_linear(close, 5)",
            "fingerprint": "fp-1",
            "status": "GENERATED",
        },
        "candidate_batch": [],
        "consecutive_duplicates": 0,
        "dedup_consecutive_failures": 0,
        "dynamic_temperature": 0.60,
        "excluded_expressions": [],
    }

    # First duplicate
    out1 = node_fn(initial_state)
    assert out1["candidate"]["status"] == CandidateStatus.DUPLICATE.value
    assert "ts_decay_linear(close, 5)" in out1["excluded_expressions"]
    assert out1["dedup_consecutive_failures"] == 1
    assert out1["dynamic_temperature"] == 0.75

    # Second duplicate (merge delta state as LangGraph does)
    state2 = {
        **initial_state,
        **out1,
        "candidate": {
            "candidate_id": "cand-2",
            "expression": "ts_zscore(ebitda, 5)",
            "fingerprint": "fp-2",
            "status": "GENERATED",
        },
    }
    out2 = node_fn(state2)
    assert out2["dedup_consecutive_failures"] == 2
    assert "ts_decay_linear(close, 5)" in out2["excluded_expressions"]
    assert "ts_zscore(ebitda, 5)" in out2["excluded_expressions"]
    assert out2["dynamic_temperature"] == 0.85

    # Third duplicate scales to 0.95
    state3 = {
        **state2,
        **out2,
        "candidate": {
            "candidate_id": "cand-3",
            "expression": "rank(volume)",
            "fingerprint": "fp-3",
            "status": "GENERATED",
        },
    }
    out3 = node_fn(state3)
    assert out3["dedup_consecutive_failures"] == 3
    assert out3["dynamic_temperature"] == 0.95

    # Recovery with unique candidate
    unique_check = MagicMock(return_value=False)
    unique_node = _dedupe(unique_check)
    state4 = {
        **state3,
        **out3,
        "candidate": {
            "candidate_id": "cand-unique",
            "expression": "trade_when(volume, rank(debt), 0)",
            "fingerprint": "fp-unique",
            "status": "GENERATED",
        },
    }
    out_unique = unique_node(state4)
    assert out_unique["candidate"]["status"] == CandidateStatus.STATIC_VALID.value
    assert out_unique["dedup_consecutive_failures"] == 0
    assert out_unique["dynamic_temperature"] == 0.60


def test_alpha_agent_injects_negative_constraints_and_temperature() -> None:
    mock_generator = MagicMock()
    mock_generator.temperature = 0.60
    agent = AlphaAgent(mock_generator)

    packet = ResearchPacket(
        packet_id="packet-1",
        source_manifest=["test-src"],
        claims=[
            ResearchClaim(
                claim_id="c-1",
                text="Operating efficiency improves future returns",
                source_ids=["src-1"],
                as_of=datetime.now(timezone.utc),
                leakage_checked=True,
            )
        ],
        hypothesis="Test hypothesis on earnings quality",
        created_at=datetime.now(timezone.utc),
    )

    excluded = ["ts_decay_linear(anl4_capex_std, 5)", "ts_zscore(anl4_ebitda_std, 5)"]
    agent.generate(
        packet,
        excluded_expressions=excluded,
        temperature=0.85,
        force_subspace=True,
    )

    assert mock_generator.temperature == 0.85
    call_args, call_kwargs = mock_generator.generate.call_args
    called_packet = call_args[0]
    # Decision 49: packet hypothesis remains clean from negative constraints
    assert called_packet.hypothesis == "Test hypothesis on earnings quality"
    assert "STRICT NEGATIVE CONSTRAINTS" not in called_packet.hypothesis
    # Negative constraints are passed via kwargs
    assert "negative_constraints" in call_kwargs
    neg_constraints = call_kwargs["negative_constraints"]
    assert (
        "CREATIVE FACTOR SYNTHESIS GUIDANCE" in str(neg_constraints)
        or "negative_constraints" in call_kwargs
    )
    assert "CREATIVE FACTOR SYNTHESIS GUIDANCE" in str(neg_constraints)
    assert "DIVERSITY EXPLORATION GUIDANCE" in str(neg_constraints)
