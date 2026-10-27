from __future__ import annotations

from datetime import datetime, timezone
from typing import Any
from unittest.mock import MagicMock

from brain_research.application.generation import AlphaGenerator, GeneratedAlphaBatch
from brain_research.application.pipeline_feasibility import ExpressionFeasibilityGate
from brain_research.application.pipeline_intent_mapper import FieldIntentMapper
from brain_research.domain.alpha_default_catalog import (
    BrainCatalog,
    CatalogField,
    CatalogOperator,
)
from brain_research.domain.models_research import (
    CanonicalHypothesisCard,
    ExpectedDirection,
    FieldIntentBinding,
    FieldIntentMap,
    IntentMapStatus,
    MappingKind,
    ResearchClaim,
    ResearchPacket,
    TransferabilityStatus,
)
from brain_research.llm_contracts.generation.schemas import GeneratedCandidate


def _catalog() -> BrainCatalog:
    return BrainCatalog(
        catalog_version="semantic-gate-test",
        fields=[
            CatalogField(
                name="sentiment_score",
                category="NEWS_SENTIMENT",
                data_type="matrix",
                unit="dimensionless",
                is_event=False,
                region="USA",
                universe="TOP3000",
                delay=1,
                coverage=1.0,
            )
        ],
        operators=[
            CatalogOperator(
                name="rank",
                category="Cross Sectional",
                min_args=1,
                max_args=1,
                signature="rank(x)",
            )
        ],
    )


def _packet() -> ResearchPacket:
    return ResearchPacket(
        packet_id="packet-semantic-gate",
        source_manifest=["source-semantic-gate"],
        claims=[
            ResearchClaim(
                claim_id="claim-semantic-gate",
                text="Sentiment information predicts equity returns.",
                source_ids=["paper-semantic-gate"],
                as_of=datetime.now(timezone.utc),
                leakage_checked=True,
            )
        ],
        hypothesis="An unmapped economic intent predicts equity returns",
        created_at=datetime.now(timezone.utc),
    )


def _card() -> CanonicalHypothesisCard:
    return CanonicalHypothesisCard(
        hypothesis_id="hyp-semantic-gate",
        goal_id="goal-semantic-gate",
        lineage_id="lineage-semantic-gate",
        statement="An unmapped economic intent predicts equity returns",
        economic_mechanism="unmapped economic intent information",
        expected_direction=ExpectedDirection.POSITIVE,
        holding_horizon_days=20,
        required_intents=["unmapped_intent"],
        target_region="USA",
        target_universe="TOP3000",
        transferability_status=TransferabilityStatus.DIRECT,
    )


def test_enforced_generation_does_not_emit_fallback_for_unmapped_intent() -> None:
    client = MagicMock()
    client.current_model_name = "test-model"
    client.last_usage = {}
    client.complete_json.return_value = GeneratedAlphaBatch(
        hypothesis="Unmapped intent hypothesis",
        candidates=[GeneratedCandidate(expression="rank(sentiment_score)")],
    )

    result = AlphaGenerator(client=client, catalog=_catalog()).generate(
        _packet(),
        canonical_hypothesis_card=_card(),
        pipeline_v2_mode="enforced",
    )

    assert result.candidates == []


def test_shadow_gate_is_not_allowed_to_dispatch_external_simulation() -> None:
    catalog = _catalog()
    card = _card()
    intent_map = FieldIntentMapper(catalog, mode="shadow").map(card)

    result = ExpressionFeasibilityGate(catalog, mode="shadow").check(
        card,
        "rank(sentiment_score)",
        field_intent_map=intent_map,
        settings={"region": "USA", "universe": "TOP3000"},
    )

    assert result.simulation_allowed is False
    assert result.blocking_gate == "REQUIRED_INTENT_COVERAGE"


def test_live_alias_is_fail_closed_for_unmapped_intent() -> None:
    result = ExpressionFeasibilityGate(_catalog(), mode="live").check(
        _card(),
        "rank(sentiment_score)",
    )

    assert result.simulation_allowed is False
    assert result.blocking_gate == "REQUIRED_INTENT_COVERAGE"


def _authoritative_mapping_fixture() -> tuple[
    BrainCatalog, CanonicalHypothesisCard, FieldIntentMap
]:
    catalog = BrainCatalog(
        catalog_version="authoritative-intent-alignment",
        fields=[
            CatalogField(
                name="actual_eps_value_quarterly",
                category="FUNDAMENTAL",
                data_type="matrix",
                unit="USD",
                region="USA",
                universe="TOP3000",
                delay=1,
                coverage=1.0,
                metadata_status="authoritative",
            ),
            CatalogField(
                name="cashflow_efficiency_rank_derivative",
                category="FUNDAMENTAL",
                data_type="matrix",
                unit="dimensionless",
                region="USA",
                universe="TOP3000",
                delay=1,
                coverage=1.0,
                metadata_status="authoritative",
            ),
            CatalogField(
                name="subindustry",
                category="CLASSIFICATION",
                data_type="group",
                unit="group",
                region="USA",
                universe="TOP3000",
                delay=1,
                coverage=1.0,
                metadata_status="authoritative",
            ),
        ],
        operators=[
            CatalogOperator(
                name="multiply",
                category="Arithmetic",
                min_args=2,
                max_args=2,
                signature="multiply(x, y)",
            ),
            CatalogOperator(
                name="rank",
                category="Cross Sectional",
                min_args=1,
                max_args=1,
                signature="rank(x)",
            ),
        ],
    )
    card = CanonicalHypothesisCard(
        hypothesis_id="hyp-authoritative-intent-alignment",
        goal_id="goal-authoritative-intent-alignment",
        lineage_id="lineage-authoritative-intent-alignment",
        statement="Accounting quality predicts returns",
        economic_mechanism="earnings and cashflow quality",
        expected_direction=ExpectedDirection.POSITIVE,
        holding_horizon_days=20,
        required_intents=["earnings_quality", "cashflow_quality"],
        target_region="USA",
        target_universe="TOP3000",
        transferability_status=TransferabilityStatus.DIRECT,
    )
    intent_map = FieldIntentMap(
        hypothesis_id=card.hypothesis_id,
        card_hash=card.card_hash,
        bindings=[
            FieldIntentBinding(
                intent="earnings_quality",
                selected_fields=["actual_eps_value_quarterly"],
                mapping_kind=MappingKind.DIRECT,
                metadata_authoritative=True,
            ),
            FieldIntentBinding(
                intent="cashflow_quality",
                selected_fields=["cashflow_efficiency_rank_derivative"],
                mapping_kind=MappingKind.DIRECT,
                metadata_authoritative=True,
            ),
        ],
        required_intents=list(card.required_intents),
        covered_intents=list(card.required_intents),
        status=IntentMapStatus.SUPPORTED,
    )
    return catalog, card, intent_map


def test_authoritative_supported_bindings_override_lexical_intent_alignment() -> None:
    catalog, card, intent_map = _authoritative_mapping_fixture()

    result = ExpressionFeasibilityGate(catalog, mode="enforced").check(
        card,
        "multiply(actual_eps_value_quarterly,cashflow_efficiency_rank_derivative)",
        field_intent_map=intent_map,
    )

    assert result.passed is True
    assert (
        "INTENT_ALIGNMENT_LOW:referenced_fields_disjoint_from_hypothesis"
        not in result.reasons
    )


def test_unbound_field_keeps_lexical_alignment_strict() -> None:
    catalog, card, intent_map = _authoritative_mapping_fixture()

    result = ExpressionFeasibilityGate(catalog, mode="enforced").check(
        card,
        "rank(subindustry)",
        field_intent_map=intent_map,
    )

    assert (
        "INTENT_ALIGNMENT_LOW:referenced_fields_disjoint_from_hypothesis"
        in result.reasons
    )
    assert result.blocking_gate == "REQUIRED_INTENT_COVERAGE"
    assert result.simulation_allowed is False


def test_expression_feasibility_gate_admits_partial_intent_coverage_in_live_mode() -> (
    None
):
    catalog = BrainCatalog(
        catalog_version="gate-partial-test",
        fields=[
            CatalogField(
                name="sentiment_score",
                category="NEWS_SENTIMENT",
                data_type="matrix",
                unit="dimensionless",
                is_event=False,
                region="USA",
                universe="TOP3000",
                delay=1,
                coverage=1.0,
            ),
            CatalogField(
                name="operating_income",
                category="FUNDAMENTAL_BASIC",
                data_type="matrix",
                unit="USD",
                is_event=False,
                region="USA",
                universe="TOP3000",
                delay=1,
                coverage=1.0,
            ),
        ],
        operators=[
            CatalogOperator(
                name="rank",
                category="Cross Sectional",
                min_args=1,
                max_args=1,
                signature="rank(x)",
            )
        ],
    )
    card = CanonicalHypothesisCard(
        hypothesis_id="hyp-multi-intent",
        goal_id="goal-multi",
        lineage_id="lineage-multi",
        statement="Multi-factor sentiment and profitability",
        economic_mechanism="Multi-factor hypothesis",
        expected_direction=ExpectedDirection.POSITIVE,
        holding_horizon_days=20,
        required_intents=["sentiment_score", "operating_profitability"],
        target_region="USA",
        target_universe="TOP3000",
        transferability_status=TransferabilityStatus.DIRECT,
    )
    intent_map = FieldIntentMapper(
        catalog,
        mode="live",
        intent_hints={"operating_profitability": ["operating_income"]},
    ).map(card)
    gate = ExpressionFeasibilityGate(catalog, mode="live")

    # Partial intent fulfillment must be blocked before simulation.
    res_partial = gate.check(card, "rank(sentiment_score)", field_intent_map=intent_map)
    assert res_partial.passed is False
    assert res_partial.simulation_allowed is False
    assert res_partial.blocking_gate == "REQUIRED_INTENT_COVERAGE"
    assert "sentiment_score" in res_partial.coverage.covered_intents
    assert "operating_profitability" in res_partial.coverage.missing_intents


def test_expression_feasibility_gate_rejects_zero_intent_coverage() -> None:
    catalog = BrainCatalog(
        catalog_version="gate-zero-test",
        fields=[
            CatalogField(
                name="sentiment_score",
                category="NEWS_SENTIMENT",
                data_type="matrix",
                unit="dimensionless",
                is_event=False,
                region="USA",
                universe="TOP3000",
                delay=1,
                coverage=1.0,
            ),
            CatalogField(
                name="subindustry",
                category="CLASSIFICATION",
                data_type="group",
                unit="group",
                is_event=False,
                region="USA",
                universe="TOP3000",
                delay=1,
                coverage=1.0,
            ),
        ],
        operators=[
            CatalogOperator(
                name="rank",
                category="Cross Sectional",
                min_args=1,
                max_args=1,
                signature="rank(x)",
            )
        ],
    )
    card = CanonicalHypothesisCard(
        hypothesis_id="hyp-zero-intent",
        goal_id="goal-zero",
        lineage_id="lineage-zero",
        statement="Sentiment hypothesis",
        economic_mechanism="Sentiment hypothesis",
        expected_direction=ExpectedDirection.POSITIVE,
        holding_horizon_days=20,
        required_intents=["sentiment_score"],
        target_region="USA",
        target_universe="TOP3000",
        transferability_status=TransferabilityStatus.DIRECT,
    )
    intent_map = FieldIntentMapper(catalog, mode="live").map(card)
    gate = ExpressionFeasibilityGate(catalog, mode="live")

    # Expression covering 0 required intents should be BLOCKED with EXPRESSION_MISSING_ALL_INTENTS
    res_zero = gate.check(card, "rank(subindustry)", field_intent_map=intent_map)
    assert res_zero.passed is False
    assert res_zero.simulation_allowed is False
    assert res_zero.blocking_gate == "REQUIRED_INTENT_COVERAGE"
    assert "EXPRESSION_MISSING_ALL_INTENTS" in res_zero.reasons


def test_semantic_intent_contract_prompt_format_is_batch_level() -> None:
    client = MagicMock()
    client.current_model_name = "test-model"
    client.last_usage = {}

    captured_kwargs: dict[str, Any] = {}

    def mock_complete(*args: Any, **kwargs: Any) -> Any:
        captured_kwargs.update(kwargs)
        return GeneratedAlphaBatch(
            hypothesis="Batch intent hypothesis",
            candidates=[GeneratedCandidate(expression="rank(sentiment_score)")],
        )

    client.complete_json = mock_complete

    generator = AlphaGenerator(client=client, catalog=_catalog())
    card = CanonicalHypothesisCard(
        hypothesis_id="hyp-batch-prompt",
        goal_id="goal-batch",
        lineage_id="lineage-batch",
        statement="Sentiment predicts returns",
        economic_mechanism="Sentiment mechanism",
        expected_direction=ExpectedDirection.POSITIVE,
        holding_horizon_days=20,
        required_intents=["sentiment_score"],
        target_region="USA",
        target_universe="TOP3000",
        transferability_status=TransferabilityStatus.DIRECT,
    )
    intent_map = FieldIntentMapper(_catalog(), mode="shadow").map(card)
    generator.generate(
        _packet(),
        canonical_hypothesis_card=card,
        field_intent_map=intent_map,
        pipeline_v2_mode="shadow",
    )

    user_p = str(captured_kwargs.get("user", ""))
    assert "SEMANTIC INTENT CONTRACT:" in user_p
    assert (
        "Construct FASTEXPR candidate expressions incorporating the target economic intents"
        in user_p
    )
