from __future__ import annotations

from brain_research.application.pipeline_feasibility import ExpressionFeasibilityGate
from brain_research.application.pipeline_intent_mapper import FieldIntentMapper
from brain_research.domain.alpha import resolve_active_catalog
from brain_research.domain.models import AlphaCandidate
from brain_research.domain.models_research import (
    CanonicalHypothesisCard,
    ResearchHypothesis,
)
from brain_research.domain.run_state import GraphStateModel


def _make_card(
    hypothesis_id: str,
    required_intents: list[str],
    target_categories: list[str],
) -> CanonicalHypothesisCard:
    return CanonicalHypothesisCard(
        hypothesis_id=hypothesis_id,
        lineage_id=hypothesis_id,
        statement=f"Statement for {hypothesis_id}",
        economic_mechanism=f"Economic mechanism for {hypothesis_id}",
        required_intents=required_intents,
        target_categories=target_categories,
    )


def test_dynamic_catalog_intent_resolution_earnings():
    catalog = resolve_active_catalog()
    card = _make_card(
        hypothesis_id="hyp-test-earnings",
        required_intents=["earnings"],
        target_categories=["Analyst", "Fundamental"],
    )

    intent_mapper = FieldIntentMapper(catalog, mode="enforced")
    intent_map = intent_mapper.map(card)

    gate = ExpressionFeasibilityGate(catalog, mode="enforced")

    # Expression uses actual_earnings_per_share_value or sales
    expr = "group_neutralize(ts_decay_linear(subtract(group_rank(ts_backfill(actual_earnings_per_share_value,60),subindustry),group_rank(ts_delta(vwap,5),subindustry)),5),subindustry)"

    result = gate.check(card, expr, field_intent_map=intent_map)

    assert result.passed or result.simulation_allowed, (
        f"Gate failed with reasons: {result.reasons}, blocking_gate: {result.blocking_gate}"
    )
    assert "earnings" in result.coverage.covered_intents


def test_dynamic_catalog_intent_resolution_operating_profitability():
    catalog = resolve_active_catalog()
    card = _make_card(
        hypothesis_id="hyp-test-prof",
        required_intents=["operating_profitability"],
        target_categories=["Fundamental"],
    )

    intent_mapper = FieldIntentMapper(
        catalog,
        mode="enforced",
        intent_hints={"operating_profitability": ["operating_income"]},
    )
    intent_map = intent_mapper.map(card)

    gate = ExpressionFeasibilityGate(catalog, mode="enforced")

    # Expression uses operating_income
    expr = "group_neutralize(ts_decay_linear(group_rank(ts_backfill(operating_income,40),subindustry),10),subindustry)"

    result = gate.check(card, expr, field_intent_map=intent_map)

    assert result.passed or result.simulation_allowed, (
        f"Gate failed with reasons: {result.reasons}, blocking_gate: {result.blocking_gate}"
    )


def test_bind_candidate_to_current_contract_mutation_inheritance():
    from brain_research.graph.nodes.common_contract_binding import (
        _bind_candidate_to_current_contract,
    )

    catalog = resolve_active_catalog()
    card = _make_card(
        hypothesis_id="hyp-parent-1",
        required_intents=["earnings"],
        target_categories=["Analyst"],
    )

    hyp = ResearchHypothesis(
        hypothesis_id="hyp-parent-1",
        statement=card.statement,
        rationale="Parent rationale",
        target_intents=["earnings"],
    )

    parent_cand = AlphaCandidate(
        candidate_id="cand-parent-1",
        expression="group_neutralize(ts_decay_linear(group_rank(ts_backfill(actual_earnings_per_share_value,60),subindustry),5),subindustry)",
        fingerprint="fp-parent-1",
        hypothesis_id="hyp-parent-1",
        card_hash=card.card_hash,
        field_intents=["earnings"],
    )

    mutated_cand = AlphaCandidate(
        candidate_id="cand-parent-1-opt-s1v0",
        expression="group_neutralize(ts_decay_linear(group_rank(ts_backfill(actual_earnings_per_share_value,60),subindustry),10),subindustry)",
        fingerprint="fp-mut-1",
        hypothesis_id="hyp-parent-1",
        lineage=["cand-parent-1", "opt-s1"],
    )

    state_model = GraphStateModel(
        run_id="run-test",
        hypothesis_card=card,
        current_hypothesis=hyp,
        candidate=parent_cand,
        catalog=catalog,
    )

    bound = _bind_candidate_to_current_contract(state_model, mutated_cand)
    assert bound is not None, "Mutated candidate must be bound successfully"
    assert bound.candidate_id == "cand-parent-1-opt-s1v0"
    assert bound.card_hash == card.card_hash


def test_optimizer_generates_step_function_smoothing_variants():
    from unittest.mock import MagicMock

    from brain_research.application.optimizer import AlphaOptimizerEngine
    from brain_research.domain.models import AlphaCandidate

    catalog = resolve_active_catalog()
    mock_modeler = MagicMock()
    mock_modeler.refine_candidate_with_llm.return_value = [
        AlphaCandidate(
            candidate_id="cand-step-zscore",
            expression="group_neutralize(ts_decay_linear(group_rank(ts_zscore(ts_backfill(actual_earnings_per_share_value,60),60),subindustry),5),subindustry)",
            fingerprint="fp-z",
        ),
        AlphaCandidate(
            candidate_id="cand-step-rank",
            expression="group_neutralize(ts_decay_linear(group_rank(ts_rank(ts_backfill(actual_earnings_per_share_value,60),60),subindustry),5),subindustry)",
            fingerprint="fp-r",
        ),
    ]
    engine = AlphaOptimizerEngine(catalog=catalog, modeler=mock_modeler)

    expr = "group_neutralize(ts_decay_linear(group_rank(ts_backfill(actual_earnings_per_share_value,60),subindustry),5),subindustry)"
    variants = engine.generate_optimization_variants(expr)

    assert any("ts_zscore(ts_backfill(" in v for v in variants), (
        f"Expected ts_zscore variant in: {variants}"
    )
    assert any("ts_rank(ts_backfill(" in v for v in variants), (
        f"Expected ts_rank variant in: {variants}"
    )
