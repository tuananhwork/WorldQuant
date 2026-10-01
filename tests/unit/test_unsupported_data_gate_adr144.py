"""Unit tests for ADR-144: Fix Unsupported Data Gate Premature Blocking.

Verifies:
1. planner_agent does NOT block when at least one required intent is supported by catalog.
2. planner_agent pivots to NEW_HYPOTHESIS with RUNNING status instead of BLOCKED when all intents are unsupported and queue is empty.
"""

from __future__ import annotations

import pytest

from brain_research.domain.alpha import (
    BrainCatalog,
    CatalogField,
    CatalogOperator,
)
from brain_research.domain.models import (
    CanonicalHypothesisCard,
    EvidenceQuality,
    ExperimentDecision,
    ResearchClaim,
    ResearchHypothesis,
    ResearchPacket,
    RunStatus,
    utc_now,
)
from brain_research.graph.nodes.planning_nodes import _planner_agent
from brain_research.graph.state import GraphStateModel


@pytest.fixture
def mock_catalog() -> BrainCatalog:
    return BrainCatalog(
        catalog_version="test-cat-144",
        fields=[
            CatalogField(
                name="ebitda",
                category="FUNDAMENTAL_BASIC",
                data_type="matrix",
                coverage=0.70,
                description="Operating profitability EBITDA",
                metadata_status="authoritative",
            ),
            CatalogField(
                name="sales",
                category="FUNDAMENTAL_BASIC",
                data_type="matrix",
                coverage=0.80,
                description="Total sales and revenues",
                metadata_status="authoritative",
            ),
            CatalogField(
                name="subindustry",
                category="GROUP",
                data_type="group",
                description="GICS subindustry classification",
                metadata_status="authoritative",
            ),
        ],
        operators=[
            CatalogOperator(name="add", min_args=2, max_args=2, metadata_status="authoritative"),
            CatalogOperator(name="subtract", min_args=2, max_args=2, metadata_status="authoritative"),
            CatalogOperator(name="multiply", min_args=2, max_args=2, metadata_status="authoritative"),
            CatalogOperator(name="divide", min_args=2, max_args=2, metadata_status="authoritative"),
            CatalogOperator(name="group_zscore", min_args=2, max_args=2, metadata_status="authoritative"),
        ],
    )


def test_planner_agent_does_not_block_when_at_least_one_intent_supported(mock_catalog: BrainCatalog) -> None:
    """When a hypothesis has a novel unresolvable intent alongside supported intents, planner_agent must NOT block."""
    packet = ResearchPacket(
        packet_id="pkt-1",
        title="Dark Pool Liquidity vs Fundamental",
        hypothesis="Dark pool shift confirms fundamental drift",
        source_manifest=["arxiv:2301.0001"],
        evidence_quality=EvidenceQuality.UNKNOWN,
        claims=[
            ResearchClaim(
                claim_id="claim-1",
                text="Dark pool liquidity and EBITDA dynamics.",
                source_ids=["arxiv:2301.0001"],
                source_tier="academic",
                as_of=utc_now(),
                leakage_checked=True,
            )
        ],
        created_at=utc_now(),
        target_categories=["FUNDAMENTAL_BASIC"],
    )

    hyp = ResearchHypothesis(
        hypothesis_id="hyp-dark-pool",
        statement="Dark pool volume share combined with EBITDA predicts returns",
        # ebitda and sales are supported; dark_pool_unsupported_metric is unresolvable
        target_intents=["ebitda", "sales", "dark_pool_unsupported_metric"],
        target_categories=["FUNDAMENTAL_BASIC"],
    )

    card = CanonicalHypothesisCard.from_hypothesis(
        hyp,
        packet=packet,
        target_region="USA",
        target_universe="TOP3000",
        target_delay="1",
    )

    state = GraphStateModel(
        run_id="run-1",
        catalog=mock_catalog,
        research_packet=packet,
        current_hypothesis=hyp,
        hypothesis_card=card,
        hypothesis_queue=[],
    )

    planner_fn = _planner_agent()
    res = planner_fn(state.model_dump(mode="json"))

    assert res.get("status") != RunStatus.BLOCKED.value, (
        f"planner_agent prematurely blocked hypothesis with supported intents! Errors: {res.get('errors')}"
    )
    assert res.get("experiment_plan") is not None, "Expected valid experiment_plan to be generated"


def test_planner_agent_pivots_new_hypothesis_instead_of_blocking_when_all_intents_unsupported(mock_catalog: BrainCatalog) -> None:
    """When 100% of intents are unsupported and queue is empty, planner_agent must pivot to NEW_HYPOTHESIS, not set BLOCKED."""
    packet = ResearchPacket(
        packet_id="pkt-1",
        title="Totally Unsupported Metric",
        hypothesis="Novel imaginary metric drives returns",
        source_manifest=["arxiv:2301.0001"],
        evidence_quality=EvidenceQuality.UNKNOWN,
        claims=[
            ResearchClaim(
                claim_id="claim-1",
                text="Imaginary metric claim.",
                source_ids=["arxiv:2301.0001"],
                source_tier="academic",
                as_of=utc_now(),
                leakage_checked=True,
            )
        ],
        created_at=utc_now(),
        target_categories=["FUNDAMENTAL_BASIC"],
    )

    hyp = ResearchHypothesis(
        hypothesis_id="hyp-imaginary",
        statement="Completely unsupported metric hypothesis",
        target_intents=["totally_unsupported_imaginary_metric_xyz"],
        target_categories=["FUNDAMENTAL_BASIC"],
    )

    card = CanonicalHypothesisCard.from_hypothesis(
        hyp,
        packet=packet,
        target_region="USA",
        target_universe="TOP3000",
        target_delay="1",
    )

    state = GraphStateModel(
        run_id="run-1",
        catalog=mock_catalog,
        research_packet=packet,
        current_hypothesis=hyp,
        hypothesis_card=card,
        hypothesis_queue=[],
    )

    planner_fn = _planner_agent()
    res = planner_fn(state.model_dump(mode="json"))

    assert res.get("status") != RunStatus.BLOCKED.value, (
        "planner_agent set hard BLOCKED status when queue was empty instead of pivoting to NEW_HYPOTHESIS"
    )
    assert res.get("research_decision") == ExperimentDecision.NEW_HYPOTHESIS.value
