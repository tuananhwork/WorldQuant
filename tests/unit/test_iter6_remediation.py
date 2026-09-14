"""Unit tests for Iteration 6 Remediation:
1. Allocation Contract Synchronization on Hypothesis Queue Pop / Pivot.
2. Turnover Smoothing Wrapper Mutation for High Turnover Candidates.
"""

from __future__ import annotations

from datetime import datetime, timezone

from brain_research.agents.alpha_agent import AlphaAgent
from brain_research.application.research import ResearchPacketBuilder
from brain_research.domain.alpha import ExpressionCompiler, default_catalog
from brain_research.domain.models import (
    EvidenceQuality,
    FalsificationCriterion,
    Horizon,
    HorizonUnit,
    ResearchHypothesis,
    ResearchPacket,
)
from brain_research.domain.research import SourceArtifact
from brain_research.graph.autonomous import (
    _allocation_contract_mismatches,
    _hypothesis_agent,
    _sync_allocation_contract_with_hypothesis,
)
from brain_research.graph.state import GraphStateModel, initial_state


def _make_dummy_packet() -> ResearchPacket:
    art = SourceArtifact(
        source_id="art-1",
        uri="https://export.arxiv.org/abs/2301.00001",
        tier="academic-paper",
        retrieved_at=datetime.now(timezone.utc),
        content_type="application/atom+xml",
        sha256="0" * 64,
        byte_size=100,
        text="<feed>mock</feed>",
        evidence_quality=EvidenceQuality.CITED,
    )
    builder = ResearchPacketBuilder()
    packet = builder.build([art], "Multi-Hypothesis Test")
    return packet.model_copy(
        update={
            "falsification_criteria": [
                FalsificationCriterion(metric="sharpe", operator="<", threshold=1.25, window="1y")
            ],
            "horizon": Horizon(value=10, unit=HorizonUnit.DAYS),
        }
    )


def test_sync_allocation_contract_with_hypothesis():
    initial_contract = {
        "allocation_id": "alloc-100",
        "selected_theme": "ANALYST_SENTIMENT",
        "target_categories": ["Analyst", "News"],
        "target_keywords": ["consensus", "revision"],
        "candidate_fields": ["consensus", "revision"],
        "allocation_candidate_fields": ["consensus", "revision"],
    }
    dupont_hyp = {
        "target_categories": ["Fundamental", "Financial"],
        "target_field_keywords": ["operating_income", "sales", "ebitda"],
    }
    synced = _sync_allocation_contract_with_hypothesis(initial_contract, dupont_hyp)
    assert synced["target_categories"] == ["Fundamental", "Financial"]
    assert synced["target_keywords"] == ["operating_income", "sales", "ebitda"]
    assert synced["candidate_fields"] == ["operating_income", "sales", "ebitda"]
    assert synced["selected_theme"] == "ANALYST_SENTIMENT"


def test_hypothesis_agent_syncs_allocation_contract_on_queue_pop():
    state_dict = initial_state(run_id="run-iter6-test", research_topic="Multi-Hypothesis Test")

    # Set initial allocation_contract with theme ANALYST_SENTIMENT
    initial_contract = {
        "allocation_id": "alloc-1",
        "selected_theme": "ANALYST_SENTIMENT",
        "target_categories": ["Analyst", "News"],
        "target_keywords": ["consensus", "revision"],
        "candidate_fields": ["consensus", "revision"],
        "allocation_candidate_fields": ["consensus", "revision"],
    }

    dupont_hyp = ResearchHypothesis(
        hypothesis_id="hyp-dupont-1",
        statement="High operating margin relative to capital generates sustained positive alpha",
        mechanism="Operating efficiency and working capital management drive DuPont returns",
        target_categories=["Fundamental", "Financial"],
        target_field_keywords=["operating_income", "sales", "ebitda"],
    )

    packet = _make_dummy_packet()

    state_dict["allocation_contract"] = initial_contract
    state_dict["research_packet"] = packet.model_dump(mode="json")
    state_dict["hypothesis_queue"] = [dupont_hyp.model_dump(mode="json")]

    # Run _hypothesis_agent to pop the DuPont hypothesis
    out_state = _hypothesis_agent(state_dict)

    assert out_state["allocation_contract"]["target_categories"] == ["Fundamental", "Financial"]
    assert "operating_income" in out_state["allocation_contract"]["target_keywords"]

    # Model validate the output state and check _allocation_contract_mismatches
    full_state = {**state_dict, **out_state}
    model = GraphStateModel.from_state(full_state)
    mismatches = _allocation_contract_mismatches(model)
    assert mismatches == [], f"Expected 0 contract mismatches, got: {mismatches}"


def test_alpha_agent_mutate_high_turnover_generates_decay_wrappers():
    catalog = default_catalog()
    compiler = ExpressionCompiler(catalog)
    agent = AlphaAgent(None, catalog=catalog)

    expr = "subtract(rank(ts_delta(sales, 5)), rank(ts_zscore(returns, 20)))"
    cand = compiler.compile(
        candidate_id="cand-high-turnover",
        expression=expr,
        lineage=["cand-root"],
        hypothesis_id="hyp-1"
    )

    # Run mutate with HIGH_TURNOVER rejection reason
    mutations = agent.mutate(cand, rejection_reasons=["HIGH_TURNOVER"])
    assert len(mutations) > 0, "Mutate should produce candidate mutations for high turnover"

    expressions = [m.expression for m in mutations]
    has_decay_5 = any("ts_decay_linear(" in e and ",5)" in e for e in expressions)
    has_decay_10 = any("ts_decay_linear(" in e and ",10)" in e for e in expressions)
    has_ts_mean = any("ts_mean(" in e for e in expressions)

    assert has_decay_5 or has_decay_10 or has_ts_mean, f"Expected turnover smoothing wrappers in {expressions}"
