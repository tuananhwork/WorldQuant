"""Tests for ADR-133: Event Field Exclusion in Research Synthesis and Allocation Contract."""

from datetime import datetime, timezone
from unittest.mock import patch

from brain_research.application.research_synthesis import (
    LLMResearchIdea,
    assemble_research_packet_from_llm_idea,
)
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


def test_allocation_contract_mismatches_ignores_event_fields_present_in_catalog() -> (
    None
):
    """Verify that _allocation_contract_mismatches does not fail when catalog event fields

    are excluded from allocation_candidate_fields by AlphaGenerator.
    """
    now = datetime.now(timezone.utc)
    regular_fields = ["sales", "working_capital", "ebitda"]
    event_fields = [
        "current_to_moving_volume_ratio_2_1555",
        "stddev_of_trading_volume_filter",
    ]
    candidate_fields = [*regular_fields, *event_fields]

    catalog = BrainCatalog(
        catalog_version="live-rich-test",
        fields=[
            *[
                CatalogField(name=name, category="FUNDAMENTAL", is_event=False)
                for name in regular_fields
            ],
            *[
                CatalogField(name=name, category="NEWS", is_event=True)
                for name in event_fields
            ],
        ],
        operators=[CatalogOperator(name="rank", min_args=1, max_args=1)],
    )

    claim = ResearchClaim(
        claim_id="claim-event-alloc",
        source_ids=["source-event-alloc"],
        as_of=now,
        leakage_checked=True,
        text="A testable fundamental mechanism.",
    )
    packet = ResearchPacket(
        packet_id="packet-event-alloc",
        source_manifest=["source-event-alloc"],
        claims=[claim],
        hypothesis="A testable fundamental mechanism.",
        created_at=now,
        target_categories=["FUNDAMENTAL"],
        target_field_keywords=candidate_fields,
    )
    hypothesis = ResearchHypothesis(
        hypothesis_id="hyp-event-alloc",
        statement="A testable fundamental mechanism.",
        lineage_id="hyp-event-alloc",
        target_categories=["FUNDAMENTAL"],
        target_field_keywords=candidate_fields,
    )
    card = CanonicalHypothesisCard.from_hypothesis(hypothesis, packet=packet)
    contract = {
        "allocation_id": "alloc-event-alloc",
        "opportunity_id": "opp-quality-111",
        "selected_theme": "FUNDAMENTAL_QUALITY",
        "target_categories": ["FUNDAMENTAL"],
        "target_keywords": candidate_fields,
        "candidate_fields": candidate_fields,
        # AlphaGenerator stripped event_fields from allocation_candidate_fields
        "allocation_candidate_fields": regular_fields,
        "unresolved_allocation_fields": event_fields,
    }
    plan = ExperimentPlan(
        plan_id="plan-event-alloc",
        hypothesis_id=hypothesis.hypothesis_id,
        objective="Test event field exclusion.",
        parameters={"allocation_contract": contract},
    )
    state = GraphStateModel.from_state(
        initial_state(
            run_id="run-event-allocation-contract",
            pipeline_v2_mode=PipelineV2Mode.ENFORCED,
        )
    ).model_copy(
        update={
            "catalog": catalog,
            "allocation_contract": contract,
            "research_packet": packet,
            "current_hypothesis": hypothesis,
            "hypothesis_card": card,
            "experiment_plan": plan,
        }
    )

    mismatches = _allocation_contract_mismatches(state)
    assert mismatches == [], (
        f"Expected no mismatches for excluded event fields, got: {mismatches}"
    )


def test_assemble_research_packet_filters_out_event_and_footnote_vector_hits() -> None:
    """Verify that assemble_research_packet_from_llm_idea filters out is_event=True and fundamental2 hits."""
    catalog = BrainCatalog(
        catalog_version="test-synth-filter",
        fields=[
            CatalogField(
                name="current_to_moving_volume_ratio_2_1555",
                category="News",
                dataset_id="news12",
                is_event=True,
                coverage=1.0,
            ),
            CatalogField(
                name="fnd2_a_sbcpnargtbysbpmtwpwrr",
                category="Fundamental",
                dataset_id="fundamental2",
                subcategory="Footnotes",
                is_event=False,
                coverage=0.80,
            ),
            CatalogField(
                name="option_breakeven_270",
                category="Option",
                dataset_id="option9",
                is_event=False,
                coverage=0.98,
            ),
            CatalogField(
                name="operating_income",
                category="Fundamental",
                dataset_id="fundamental6",
                is_event=False,
                coverage=0.50,
            ),
        ],
        operators=[CatalogOperator(name="rank", min_args=1, max_args=1)],
    )

    idea = LLMResearchIdea(
        anomaly_name="Liquidity Exhaustion and Option Breakeven Skew",
        factor_category="VOLUME_LIQUIDITY",
        economic_rationale="Lit-exchange liquidity exhaustion coupled with option breakeven skew.",
        market_mechanism="Market maker inventory constraints and asymmetric information.",
        expected_direction="NEGATIVE",
        target_categories=["PRICE VOLUME", "OPTION", "FUNDAMENTAL"],
        target_field_keywords=["turnover_ratio", "vwap_deviation"],
        target_data_descriptions=["Daily volume and option breakeven skew"],
        holding_horizon_days=20,
        falsification_criteria=["Sharpe < 0.5"],
    )

    mock_hits = [
        {"name": "current_to_moving_volume_ratio_2_1555"},
        {"name": "fnd2_a_sbcpnargtbysbpmtwpwrr"},
        {"name": "option_breakeven_270"},
        {"name": "operating_income"},
    ]

    with patch(
        "brain_research.application.research_idea_packet.search_vector_datafields",
        return_value=mock_hits,
    ):
        packet = assemble_research_packet_from_llm_idea(idea, catalog=catalog)

    kws = packet.target_field_keywords
    assert "current_to_moving_volume_ratio_2_1555" not in kws
    assert "fnd2_a_sbcpnargtbysbpmtwpwrr" not in kws
    assert "option_breakeven_270" in kws
    assert "operating_income" in kws
