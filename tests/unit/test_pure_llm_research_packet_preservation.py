from __future__ import annotations

from datetime import datetime, timezone
from unittest.mock import MagicMock

from brain_research.application.manager import ResearchManager
from brain_research.domain.alpha import default_catalog
from brain_research.domain.models import (
    EvidenceQuality,
    ExpectedDirection,
    FalsificationCriterion,
    Horizon,
    HorizonUnit,
    HypothesisFormulation,
    PolicySnapshot,
    ResearchClaim,
    ResearchGoal,
    ResearchHypothesisBatch,
    ResearchPacket,
)
from brain_research.graph.nodes.hypothesis_nodes import _hypothesis_agent
from brain_research.graph.nodes.research_nodes import _research_manager
from brain_research.graph.state import initial_state


def _sample_pure_llm_packet() -> ResearchPacket:
    now = datetime.now(timezone.utc)
    return ResearchPacket(
        packet_id="pkt-pure-llm-1",
        source_manifest=["synthetic://llm-research/pkt-pure-llm-1"],
        claims=[
            ResearchClaim(
                claim_id="clm-flow-1",
                text="Economic Rationale: Informed institutional order flow imbalance creates multi-day price continuation.",
                source_ids=["synthetic://llm-research/pkt-pure-llm-1"],
                as_of=now,
                leakage_checked=True,
            ),
            ResearchClaim(
                claim_id="clm-flow-2",
                text="Market Mechanism: Institutional order splitting causes autocorrelation in signed volume.",
                source_ids=["synthetic://llm-research/pkt-pure-llm-1"],
                as_of=now,
                leakage_checked=True,
            ),
        ],
        hypothesis="Order Flow Imbalance Momentum: Institutional order splitting creates autocorrelation in signed volume.",
        title="Order Flow Imbalance Momentum",
        abstract="Institutional order splitting creates autocorrelation in signed volume.",
        mechanism="Institutional order splitting creates autocorrelation in signed volume.",
        expected_direction=ExpectedDirection.POSITIVE,
        horizon=Horizon(value=5, unit=HorizonUnit.DAYS),
        falsification_criteria=[
            FalsificationCriterion(
                metric="sharpe", operator="<", threshold=1.25, window="in-sample"
            )
        ],
        target_categories=["Price Volume"],
        target_field_keywords=["volume", "vwap", "close"],
        target_data_descriptions=[
            "trading volume",
            "volume weighted average price",
            "closing price",
        ],
        evidence_quality=EvidenceQuality.SYNTHETIC_LLM_DEDUPLICATED,
        created_at=now,
    )


def test_research_manager_preserves_packet_in_allocation() -> None:
    packet = _sample_pure_llm_packet()
    manager = ResearchManager()
    goal = ResearchGoal(
        goal_id="goal-test",
        description="Autonomous quantitative research",
        max_hypotheses=3,
        max_experiments_per_hypothesis=2,
    )

    alloc = manager.allocate(
        goal=goal,
        hypotheses=[],
        experiments=[],
        packet=packet,
        preferred_theme="PRICE_VOLUME_REVERSION",
    )

    assert "Order Flow Imbalance Momentum" in alloc.objective
    assert alloc.metadata.get("packet_id") == packet.packet_id
    assert alloc.metadata.get("title") == packet.title


def test_research_manager_node_passes_packet() -> None:
    packet = _sample_pure_llm_packet()
    state = initial_state(run_id="run-mgr-test", workflow_mode="autonomous")
    state["research_packet"] = packet.model_dump(mode="json")
    state["research_topic"] = "Price Volume Momentum"

    node = _research_manager()
    out = node(state)

    alloc = out.get("research_allocation")
    assert alloc is not None
    assert "Order Flow Imbalance Momentum" in alloc.get("objective", "")


def test_hypothesis_agent_preserves_pure_llm_packet_and_calls_llm_formulation() -> None:
    catalog = default_catalog()
    packet = _sample_pure_llm_packet()
    state = initial_state(run_id="run-hyp-test", workflow_mode="autonomous")
    state["catalog"] = catalog.model_dump(mode="json")
    state["research_packet"] = packet.model_dump(mode="json")
    state["policy"] = PolicySnapshot(
        version="p1", autonomous_submit_enabled=False
    ).model_dump(mode="json")
    state["research_allocation"] = {
        "allocation_id": "alloc-test",
        "action": "EXPLORE_NEW_HYPOTHESIS",
        "objective": f"Explore fresh research opportunity in {packet.title}",
        "selected_theme": "PRICE_MOMENTUM_REVERSAL",
        "priority": 7,
        "metadata": {
            "title": packet.title,
            "packet_id": packet.packet_id,
            "opportunity_id": "opp-test",
        },
    }

    mock_client = MagicMock()
    mock_batch = ResearchHypothesisBatch(
        hypotheses=[
            HypothesisFormulation(
                title="Order Flow Imbalance Momentum",
                statement="Persistent institutional order flow imbalance predicts short-term price continuation.",
                rationale="Large traders split orders across execution horizons, causing auto-correlated volume pressure.",
                mechanism="Institutional order splitting creates multi-day autocorrelation in net buying pressure.",
                expected_direction="positive",
                holding_horizon_days=5,
                target_proxies=["volume", "returns"],
                target_intents=["volume", "returns"],
                target_field_keywords=["volume", "vwap", "close"],
                target_data_descriptions=[
                    "trading volume",
                    "volume weighted average price",
                ],
                supporting_claim_ids=["clm-flow-1", "clm-flow-2"],
                falsification_criteria=[
                    "Sharpe ratio below 1.25",
                    "Turnover above 40%",
                ],
                falsification_thresholds={"sharpe": 1.25, "turnover": 0.40},
                target_categories=["PRICE_VOLUME"],
                assumptions=["Sufficient market liquidity"],
            )
        ]
    )
    mock_client.complete_json.return_value = mock_batch

    out = _hypothesis_agent(state, llm_client=mock_client)

    assert mock_client.complete_json.called, (
        "LLM client must be called for hypothesis formulation"
    )
    curr_hyp = out.get("current_hypothesis")
    assert curr_hyp is not None
    assert curr_hyp["title"] == "Order Flow Imbalance Momentum"
    assert "order flow imbalance" in curr_hyp["statement"].lower()
    assert "clm-flow-1" in curr_hyp["supporting_claim_ids"]
    assert "Multi-Horizon Trend Exhaustion" not in curr_hyp["statement"]
    # Check that packet hypothesis was NOT overwritten by static template
    out_packet = out.get("research_packet")
    assert out_packet is not None
    assert "order flow imbalance" in out_packet["hypothesis"].lower()


def test_hypothesis_agent_graceful_offline_fallback_when_client_is_none() -> None:
    catalog = default_catalog()
    packet = _sample_pure_llm_packet()
    state = initial_state(run_id="run-fallback-test", workflow_mode="autonomous")
    state["catalog"] = catalog.model_dump(mode="json")
    state["research_packet"] = packet.model_dump(mode="json")
    state["policy"] = PolicySnapshot(
        version="p1", autonomous_submit_enabled=False
    ).model_dump(mode="json")
    state["research_allocation"] = {
        "allocation_id": "alloc-test",
        "action": "EXPLORE_NEW_HYPOTHESIS",
        "objective": f"Explore fresh research opportunity in {packet.title}",
        "selected_theme": "PRICE_MOMENTUM_REVERSAL",
        "priority": 7,
        "metadata": {
            "title": packet.title,
            "packet_id": packet.packet_id,
            "opportunity_id": "opp-test",
        },
    }

    out = _hypothesis_agent(state, llm_client=None)
    curr_hyp = out.get("current_hypothesis")
    assert curr_hyp is not None
    assert len(curr_hyp["statement"]) > 0


def test_zero_opportunity_engine_in_hypothesis_nodes() -> None:
    """Verify that hypothesis_nodes.py has zero references to ResearchOpportunityEngine or opportunity seeding (Decision 91)."""
    import inspect

    import brain_research.graph.nodes.hypothesis_nodes as hn_module

    src = inspect.getsource(hn_module)
    assert "ResearchOpportunityEngine" not in src, (
        "Static opportunity template engine must not be referenced in hypothesis_nodes"
    )
    assert "opportunity_seed_hypothesis" not in src, (
        "opportunity_seed_hypothesis must be eliminated"
    )
    assert "formulate_hypothesis_from_opportunity" not in src, (
        "formulate_hypothesis_from_opportunity must be eliminated"
    )
