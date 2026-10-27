"""Tests verifying fresh research packet invalidates stale hypothesis queue (ADR-208)."""

from __future__ import annotations

from datetime import datetime, timezone
from unittest.mock import MagicMock

from brain_research.domain.alpha import default_catalog
from brain_research.domain.models_research import (
    ResearchClaim,
    ResearchHypothesis,
    ResearchPacket,
)
from brain_research.domain.run_state import GraphState
from brain_research.graph.nodes.hypothesis_nodes import _hypothesis_agent
from brain_research.llm_contracts.hypothesis.schemas import (
    HypothesisFormulation,
    ResearchHypothesisBatch,
)


def test_fresh_packet_invalidates_stale_hypothesis_queue() -> None:
    """Verify that when current_packet has a new packet_id, hypothesis_agent formulates from the new packet instead of popping stale queue items."""
    stale_queued_hyp = ResearchHypothesis(
        hypothesis_id="hyp-stale-packet-1",
        packet_id="pkt-stale-packet-1",
        title="Stale Old Hypothesis",
        statement="Stale old hypothesis statement from iteration 1.",
    )

    new_packet = ResearchPacket(
        packet_id="pkt-brand-new-packet-2",
        source_manifest=["src-manifest-2"],
        claims=[
            ResearchClaim(
                claim_id="c2",
                text="fresh new claim",
                source_ids=["src2"],
                as_of=datetime.now(timezone.utc),
                leakage_checked=True,
            )
        ],
        hypothesis="Brand new hypothesis on delta-hedging overshoot.",
        mechanism="Option delta hedging dynamic overshoot.",
        created_at=datetime.now(timezone.utc),
    )

    mock_client = MagicMock()
    mock_client.complete_json.return_value = ResearchHypothesisBatch(
        hypotheses=[
            HypothesisFormulation(
                title="Fresh New Anomaly",
                statement="Brand new hypothesis on delta-hedging overshoot formulated by LLM.",
            )
        ]
    )

    state: GraphState = {
        "run_id": "run-test-stale-queue",
        "iteration_id": "iteration-2",
        "status": "RUNNING",
        "catalog": default_catalog().model_dump(mode="json"),
        "research_packet": new_packet.model_dump(mode="json"),
        "hypothesis_queue": [stale_queued_hyp.model_dump(mode="json")],
        "hypotheses": [],
    }

    output = _hypothesis_agent(state, llm_client=mock_client)

    # Must formulate from new packet, NOT pop the stale hypothesis from packet 1
    curr_h = output.get("current_hypothesis", {})
    assert curr_h.get("packet_id") == "pkt-brand-new-packet-2"
    assert "delta-hedging" in curr_h.get("statement", "") or "Brand new" in curr_h.get(
        "title", ""
    )
    assert curr_h.get("hypothesis_id") != "hyp-stale-packet-1"
