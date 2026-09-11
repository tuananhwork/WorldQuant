from __future__ import annotations

from datetime import datetime, timezone
from unittest.mock import MagicMock

from brain_research.application.generation import AlphaGenerator, GeneratedAlphaBatch
from brain_research.application.pipeline_contracts import (
    ExpressionFeasibilityGate,
    FieldIntentMapper,
)
from brain_research.domain.alpha import BrainCatalog, CatalogField, CatalogOperator
from brain_research.domain.models import (
    CanonicalHypothesisCard,
    ExpectedDirection,
    ResearchClaim,
    ResearchPacket,
    TransferabilityStatus,
)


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
        expressions=["rank(sentiment_score)"],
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

    assert result.shadow_only is True
    assert result.simulation_allowed is False


def test_live_alias_is_fail_closed_for_unmapped_intent() -> None:
    result = ExpressionFeasibilityGate(_catalog(), mode="live").check(
        _card(),
        "rank(sentiment_score)",
    )

    assert result.simulation_allowed is False
    assert result.blocking_gate == "REQUIRED_INTENT_COVERAGE"
