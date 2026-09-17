from datetime import datetime, timezone
from typing import Any
from unittest.mock import MagicMock

from brain_research.domain.alpha import ExpressionCompiler, default_catalog
from brain_research.domain.models import (
    EvidenceQuality,
    HypothesisFormulation,
    HypothesisStatus,
    ResearchHypothesis,
    ResearchPacket,
)
from brain_research.domain.research import SourceArtifact
from brain_research.graph.nodes.hypothesis_nodes import _hypothesis_agent
from brain_research.graph.state import GraphStateModel


def _make_test_packet() -> ResearchPacket:
    art = SourceArtifact(
        source_id="art-1",
        uri="https://export.arxiv.org/abs/2301.00001",
        tier="academic-paper",
        retrieved_at=datetime.now(timezone.utc),
        content_type="application/atom+xml",
        sha256="0" * 64,
        byte_size=100,
        text="<feed>mock academic feed text</feed>",
        evidence_quality=EvidenceQuality.CITED,
    )
    from brain_research.application.research import ResearchPacketBuilder
    builder = ResearchPacketBuilder()
    packet = builder.build([art], "Old Original Topic")
    return packet


def test_hypothesis_agent_does_not_reject_pivoted_formulation_on_divergence():
    packet = _make_test_packet()
    packet = packet.model_copy(update={"hypothesis": "Old Falsified Statement"})

    old_hyp = ResearchHypothesis(
        hypothesis_id="hyp-old-1",
        packet_id=packet.packet_id,
        goal_id="goal-1",
        statement="Old Falsified Statement",
        status=HypothesisStatus.REJECTED,
        lineage_id="hyp-old-1",
    )

    state = GraphStateModel(
        run_id="run-pivot-1",
        iteration_id="iteration-1",
        research_packet=packet,
        current_hypothesis=old_hyp,
        hypotheses=[old_hyp],
        research_decision="PIVOT",
    ).to_state()

    mock_llm = MagicMock()
    pivoted_formulation = HypothesisFormulation(
        title="Novel Disagreement Arbitrage",
        statement="Sell-side disagreement and target price revision velocity predict return momentum.",
        rationale="Disagreement causes delayed price discovery",
        mechanism="Disagreement drift",
        expected_direction="positive",
        holding_horizon_days=10,
        target_proxies=["analyst_disagreement"],
        target_intents=["returns"],
        target_field_keywords=["returns"],
        target_data_descriptions=["Analyst revision drift"],
        supporting_claim_ids=[packet.claims[0].claim_id] if packet.claims else [],
        falsification_criteria=[],
        falsification_thresholds={},
        target_categories=["Analyst"],
        assumptions=[],
    )
    mock_llm.complete_json.return_value = pivoted_formulation

    res = _hypothesis_agent(state, llm_client=mock_llm)
    assert res.get("current_hypothesis") is not None
    assert "Sell-side disagreement" in res["current_hypothesis"]["statement"], "Pivoted statement must be accepted, not discarded"


def test_ts_regression_zero_lookback_rejected_by_ast_compiler():
    compiler = ExpressionCompiler(default_catalog())
    v = compiler.validate("ts_regression(close, 20, 0, 0)")
    assert not v.valid, "ts_regression with 0 lookback/lag should be invalid"
    assert any("INVALID_LOOKBACK_WINDOW" in err or "positive" in err or "lookback" in err for err in v.errors)
