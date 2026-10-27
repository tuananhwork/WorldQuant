"""Unit tests for ADR-144: Fix Unsupported Data Gate Premature Blocking.

Verifies:
1. planner_agent does NOT block when at least one required intent is supported by catalog.
2. planner_agent pivots to NEW_HYPOTHESIS with RUNNING status instead of BLOCKED when all intents are unsupported and queue is empty.
"""

from __future__ import annotations

import pytest

from brain_research.domain.alpha_default_catalog import (
    BrainCatalog,
    CatalogField,
    CatalogOperator,
)
from brain_research.domain.models_core import RunStatus, utc_now
from brain_research.domain.models_research import (
    CanonicalHypothesisCard,
    EvidenceQuality,
    ResearchClaim,
    ResearchHypothesis,
    ResearchPacket,
)
from brain_research.domain.run_state import GraphStateModel
from brain_research.graph.nodes.planning_nodes import _planner_agent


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
            CatalogOperator(
                name="add", min_args=2, max_args=2, metadata_status="authoritative"
            ),
            CatalogOperator(
                name="subtract", min_args=2, max_args=2, metadata_status="authoritative"
            ),
            CatalogOperator(
                name="multiply", min_args=2, max_args=2, metadata_status="authoritative"
            ),
            CatalogOperator(
                name="divide", min_args=2, max_args=2, metadata_status="authoritative"
            ),
            CatalogOperator(
                name="group_zscore",
                min_args=2,
                max_args=2,
                metadata_status="authoritative",
            ),
        ],
    )


def test_planner_agent_does_not_block_when_at_least_one_intent_supported(
    mock_catalog: BrainCatalog,
) -> None:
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
    assert res.get("experiment_plan") is not None, (
        "Expected valid experiment_plan to be generated"
    )


def test_planner_agent_passes_through_when_all_intents_unsupported(
    mock_catalog: BrainCatalog,
) -> None:
    """Phase 3 Refactor: When 100% of intents are unsupported by FieldIntentMapper,
    planner_agent must NOT block or pivot to NEW_HYPOTHESIS.

    Instead, it must create an ExperimentPlan and allow the hypothesis to proceed
    to downstream VFR (Vector Field Retrieval) for proper semantic validation.

    The old behavior (EARLY_UNSUPPORTED_DATA_GATE_PIVOT_NEW_HYPOTHESIS) has been
    removed. This test verifies the new pass-through behavior.
    """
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

    # Phase 3: planner must NOT set BLOCKED status
    assert res.get("status") != RunStatus.BLOCKED.value, (
        "planner_agent must not set BLOCKED status for unsupported intents (Phase 3 refactor). "
        "Validation is delegated to downstream VFR."
    )
    # Phase 3: planner must produce an ExperimentPlan (pass-through, not early exit)
    assert res.get("experiment_plan") is not None, (
        "planner_agent must produce an experiment_plan even when FieldIntentMapper "
        "reports UNSUPPORTED. VFR handles actual field validation downstream."
    )
    # Phase 3: EARLY_UNSUPPORTED_DATA_GATE_PIVOT_NEW_HYPOTHESIS must never appear
    audit_events = res.get("audit_events", [])
    event_types = [e.get("event_type", "") for e in audit_events]
    assert "EARLY_UNSUPPORTED_DATA_GATE_PIVOT_NEW_HYPOTHESIS" not in event_types, (
        "EARLY_UNSUPPORTED_DATA_GATE_PIVOT_NEW_HYPOTHESIS must be removed from planner."
    )
