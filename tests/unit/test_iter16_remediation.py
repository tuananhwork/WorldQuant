"""Unit tests for Iteration 16 remediation fixes:
1. Catalog fallback add accumulation limit (< 3 add operators).
2. Packet ID and supporting claim binding on re-research.
3. Required intent fields preservation on group_neutralize(group_rank(...)) mutations.
"""

from __future__ import annotations

from brain_research.application.ast_validator import check_add_accumulation
from brain_research.application.generation import _catalog_fallback_expressions
from brain_research.domain.alpha import ExpressionCompiler, default_catalog
from brain_research.domain.models import (
    CanonicalHypothesisCard,
    ExpectedDirection,
    FalsificationCriterion,
    Horizon,
    HorizonUnit,
    ResearchClaim,
    ResearchHypothesis,
    ResearchPacket,
    TransferabilityStatus,
)
from brain_research.graph.nodes.common import _bind_candidate_to_current_contract
from brain_research.graph.nodes.research_nodes import _research_agent
from brain_research.graph.state import GraphStateModel


def test_catalog_fallback_add_accumulation_limit():
    """Verify that catalog fallback expressions never contain 3 or more add operators."""
    catalog = default_catalog()
    required_fields = ["sales", "equity", "assets", "capex", "inventory", "net_income"]

    fallbacks = _catalog_fallback_expressions(
        catalog,
        limit=60,
        required_fields=required_fields,
        selection_seed="iter16_test_seed",
    )

    assert len(fallbacks) > 0, "Fallback expressions should be generated"
    for expr in fallbacks:
        is_trap, err_msg = check_add_accumulation(expr)
        assert not is_trap, f"Fallback expression '{expr}' failed add accumulation check: {err_msg}"


def test_packet_id_and_claim_rebind_on_reresearch():
    """Verify active hypothesis and queued hypotheses rebind supporting claims when a new packet is ingested."""
    catalog = default_catalog()

    packet1 = ResearchPacket(
        packet_id="pkt-turn1-001",
        source_manifest=["https://arxiv.org/abs/2101.00001"],
        claims=[
            ResearchClaim(
                claim_id="claim-turn1-1",
                text="Turn 1 claim text",
                source_ids=["src1"],
                as_of="2026-01-01T00:00:00Z",
                leakage_checked=True,
            )
        ],
        hypothesis="Old hypothesis statement",
        created_at="2026-01-01T00:00:00Z",
    )

    packet2 = ResearchPacket(
        packet_id="pkt-turn2-002",
        source_manifest=["https://arxiv.org/abs/2101.00002"],
        claims=[
            ResearchClaim(
                claim_id="claim-turn2-99",
                text="Turn 2 new research claim",
                source_ids=["src2"],
                as_of="2026-01-02T00:00:00Z",
                leakage_checked=True,
            )
        ],
        hypothesis="New hypothesis statement from turn 2",
        created_at="2026-01-02T00:00:00Z",
    )

    hyp = ResearchHypothesis(
        hypothesis_id="hyp-001",
        statement="Analyst Disagreement & Earnings Revision",
        mechanism="Analyst disagreement causes mispricing",
        expected_direction=ExpectedDirection.POSITIVE,
        horizon=Horizon(value=10, unit=HorizonUnit.DAYS),
        falsification_criteria=[FalsificationCriterion(metric="sharpe", operator=">", threshold=1.0, window="1y")],
        supporting_claim_ids=["claim-turn1-1"],
    )

    state = GraphStateModel(
        run_id="run-test-rebind",
        iteration_id="iter-2",
        research_packet=packet1,
        current_hypothesis=hyp,
        hypothesis_queue=[hyp.model_dump(mode="json")],
        catalog=catalog,
    )

    research_fn = _research_agent(provider=None, seed_packet=packet2)
    output = research_fn(state.model_dump(mode="json"))

    assert output["research_packet"]["packet_id"] == "pkt-turn2-002"
    assert "current_hypothesis" in output
    updated_hyp = output["current_hypothesis"]
    assert "claim-turn2-99" in updated_hyp["supporting_claim_ids"]


def test_intent_coverage_preservation_on_group_neutralize_mutation():
    """Verify group_neutralize(group_rank(...)) mutation preserves required field_intents."""
    catalog = default_catalog()
    compiler = ExpressionCompiler(catalog)

    hyp = ResearchHypothesis(
        hypothesis_id="hyp-intent-001",
        statement="Test hypothesis for intent preservation",
        mechanism="Test mechanism",
        expected_direction=ExpectedDirection.POSITIVE,
        horizon=Horizon(value=10, unit=HorizonUnit.DAYS),
        falsification_criteria=[FalsificationCriterion(metric="sharpe", operator=">", threshold=1.0, window="1y")],
        target_intents=["fundamental", "earnings"],
        target_field_keywords=["working_capital", "retained_earnings"],
    )

    card = CanonicalHypothesisCard.from_hypothesis(hyp)
    card_data = card.model_dump(mode="json", exclude={"card_hash"})
    card_data["transferability_status"] = TransferabilityStatus.DIRECT.value
    card = CanonicalHypothesisCard.model_validate(card_data)

    parent_expr = "subtract(ts_zscore(working_capital, 20), ts_zscore(retained_earnings, 20))"
    parent_cand = compiler.compile(
        candidate_id="cand-parent-1",
        expression=parent_expr,
        hypothesis_id="hyp-intent-001",
    )
    parent_cand = parent_cand.model_copy(update={"field_intents": ["fundamental", "earnings"]})

    mut_expr = f"group_neutralize(group_rank({parent_expr}, subindustry), subindustry)"
    val_mut = compiler.validate(mut_expr)
    assert val_mut.valid, "Mutated expression must be syntactically valid"

    mut_cand = compiler.compile(
        candidate_id="cand-mut-1",
        expression=val_mut.normalized_expression,
        hypothesis_id="hyp-intent-001",
    )

    combined_intents = list(dict.fromkeys((parent_cand.field_intents or []) + (card.required_intents or [])))
    mut_cand = mut_cand.model_copy(update={"field_intents": combined_intents})

    state = GraphStateModel(
        run_id="run-test-intent",
        iteration_id="iter-1",
        hypothesis_card=card,
        current_hypothesis=hyp,
        candidate=mut_cand,
        catalog=catalog,
    )

    bound_cand = _bind_candidate_to_current_contract(state, mut_cand)
    assert bound_cand is not None, "Bound candidate should pass contract gate"
    assert "fundamental" in bound_cand.field_intents
    assert "earnings" in bound_cand.field_intents
