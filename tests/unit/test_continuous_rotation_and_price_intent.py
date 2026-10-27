from __future__ import annotations

from unittest.mock import MagicMock

from brain_research.application.pipeline_contracts import CanonicalHypothesisCard
from brain_research.application.pipeline_feasibility import ExpressionFeasibilityGate
from brain_research.application.pipeline_intent_mapper import FieldIntentMapper
from brain_research.domain.alpha import default_catalog, resolve_active_catalog
from brain_research.domain.models import AlphaCandidate, ExperimentDecision
from brain_research.domain.models_core import RunStatus
from brain_research.domain.models_research import ResearchHypothesis
from brain_research.domain.run_state import GraphStateModel


def test_vwap_matches_returns_and_price_intents():
    catalog = default_catalog()
    gate = ExpressionFeasibilityGate(catalog, mode="enforced")

    assert gate._is_field_matching_intent("vwap", "returns"), (
        "vwap must match returns intent"
    )
    assert gate._is_field_matching_intent("close", "returns"), (
        "close must match returns intent"
    )
    assert gate._is_field_matching_intent("returns", "momentum"), (
        "returns must match momentum intent"
    )
    assert gate._is_field_matching_intent("vwap", "price_volume"), (
        "vwap must match price_volume intent"
    )


def test_price_volume_divergence_passes_gate_with_volume_and_returns_intents():
    catalog = resolve_active_catalog()
    card = CanonicalHypothesisCard(
        hypothesis_id="hyp-pv-test",
        lineage_id="hyp-pv-test",
        statement="Price volume divergence hypothesis",
        economic_mechanism="Volume exhaustion leads to mean reversion",
        required_intents=["volume", "returns"],
        target_categories=["Price Volume"],
    )

    intent_mapper = FieldIntentMapper(catalog, mode="enforced")
    intent_map = intent_mapper.map(card)

    gate = ExpressionFeasibilityGate(catalog, mode="enforced")

    # Expression uses volume and vwap divergence
    expr = "group_rank(subtract(zscore(volume), zscore(divide(subtract(vwap, ts_mean(vwap, 10)), max(abs(parkinson_volatility_20), 0.01)))), market)"

    result = gate.check(card, expr, field_intent_map=intent_map)
    assert result.passed or result.simulation_allowed, (
        f"Gate must pass or allow simulation, reasons: {result.reasons}"
    )
    assert "volume" in result.coverage.covered_intents
    assert "returns" in result.coverage.covered_intents


def test_expression_gate_blocked_rotates_to_new_hypothesis():
    from brain_research.graph.nodes.expression_nodes import _expression_agent

    card = CanonicalHypothesisCard(
        hypothesis_id="hyp-blocked-test",
        lineage_id="hyp-blocked-test",
        statement="Unsupported hypothesis",
        economic_mechanism="Mechanism",
        required_intents=["earnings"],
        target_categories=["Analyst"],
    )
    hyp = ResearchHypothesis(
        hypothesis_id="hyp-blocked-test",
        statement="Unsupported hypothesis",
        target_intents=["earnings"],
    )

    state = GraphStateModel(
        run_id="run-test-cont",
        hypothesis_card=card,
        current_hypothesis=hyp,
        hypothesis_queue=[],
        status=RunStatus.RUNNING,
    )

    # Mock generator that returns invalid expression
    generator = MagicMock()
    mock_cand = AlphaCandidate(
        candidate_id="cand-inv-1",
        expression="invalid_field_unknown_12345",
        fingerprint="fp-inv-1",
        lineage=["test"],
    )
    generator.generate.return_value = MagicMock(
        expressions=["invalid_field_unknown_12345"],
        candidates=[mock_cand],
        prompt_hash="hash" * 16,
        prompt_version="v1",
        usage_data={},
        selected_prompt_fields=[],
    )

    node = _expression_agent(generator=generator)
    result_state = node(state.model_dump(mode="json"))

    # Must NOT block the entire run! Must rotate to NEW_HYPOTHESIS and remain RUNNING
    assert result_state["status"] == RunStatus.RUNNING.value
    assert result_state["research_decision"] == ExperimentDecision.NEW_HYPOTHESIS.value
