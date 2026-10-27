"""Tests for dataset-driven allocation contract mismatch handling."""

from datetime import datetime, timezone

from brain_research.domain.alpha_default_catalog import (
    BrainCatalog,
    CatalogField,
    CatalogOperator,
)
from brain_research.domain.models import ExperimentPlan
from brain_research.domain.models_research import (
    CanonicalHypothesisCard,
    PipelineV2Mode,
    ResearchClaim,
    ResearchHypothesis,
    ResearchPacket,
)
from brain_research.domain.run_state import GraphStateModel, initial_state
from brain_research.graph.nodes.hypothesis_contract_mismatches import (
    _allocation_contract_mismatches,
)


def test_allocation_contract_mismatches_allows_none_theme_in_dataset_driven_mode() -> (
    None
):
    """Verify that _allocation_contract_mismatches does not block with

    ALLOCATION_CONTRACT_THEME_MISSING when running under dataset-driven exploration
    (ADR-200 / ADR-201) where selected_theme is None.
    """
    now = datetime.now(timezone.utc)
    fields = ["implied_volatility_put_30", "implied_volatility_call_30", "volume"]

    catalog = BrainCatalog(
        catalog_version="test-catalog",
        fields=[
            CatalogField(name=name, category="OPTION", is_event=False)
            for name in fields
        ],
        operators=[CatalogOperator(name="rank", min_args=1, max_args=1)],
    )

    claim = ResearchClaim(
        claim_id="claim-ds-alloc",
        source_ids=["source-ds-alloc"],
        as_of=now,
        leakage_checked=True,
        text="Options volatility skew divergence.",
    )
    packet = ResearchPacket(
        packet_id="pkt-ds-alloc",
        source_manifest=["source-ds-alloc"],
        claims=[claim],
        hypothesis="Options volatility skew divergence.",
        created_at=now,
        target_categories=["OPTION"],
        target_field_keywords=fields,
    )
    hypothesis = ResearchHypothesis(
        hypothesis_id="hyp-ds-alloc",
        statement="Options volatility skew divergence.",
        lineage_id="hyp-ds-alloc",
        target_categories=["OPTION"],
        target_field_keywords=fields,
    )
    card = CanonicalHypothesisCard.from_hypothesis(hypothesis, packet=packet)
    contract_payload = {
        "allocation_id": "alloc-ds-12345",
        "opportunity_id": None,
        "selected_theme": None,
        "objective": "Explore options anomaly via dataset reservoir",
        "target_categories": ["OPTION"],
        "target_keywords": fields,
        "candidate_fields": fields,
        "allocation_candidate_fields": fields,
        "target_datasets": ["ds_options_surface"],
        "dataset_capabilities_brief": "Options implied volatility metrics",
    }
    plan = ExperimentPlan(
        plan_id="plan-ds-alloc",
        hypothesis_id="hyp-ds-alloc",
        objective="Test options anomaly.",
        parameters={
            "allocation_contract": contract_payload,
        },
    )

    raw_state = initial_state(
        run_id="run-ds-exploration-test",
        iteration_id="iteration-6",
        workflow_mode="autonomous",
        research_topic="autonomous-data-driven-exploration",
        pipeline_v2_mode=PipelineV2Mode.ENFORCED,
    )
    state = GraphStateModel.from_state(raw_state)
    state.catalog = catalog
    state.current_hypothesis = hypothesis
    state.research_packet = packet
    state.hypothesis_card = card
    state.experiment_plan = plan
    state.allocation_contract = contract_payload

    mismatches = _allocation_contract_mismatches(state)
    assert "ALLOCATION_CONTRACT_THEME_MISSING" not in mismatches
    assert mismatches == []
