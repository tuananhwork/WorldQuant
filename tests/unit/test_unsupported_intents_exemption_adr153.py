"""Unit tests for ADR-153: Exemption of Unsupported Intents from Preflight Gate.

Verifies:
1. When an economic intent has no catalog field (UNSUPPORTED), ExpressionFeasibilityGate does NOT demand its coverage.
2. An expression covering only the supported intents is allowed to simulate without REQUIRED_INTENT_COVERAGE blockage.
3. Missing a supported intent still correctly blocks the expression with REQUIRED_INTENT_COVERAGE.
"""

from __future__ import annotations

import pytest

from brain_research.application.pipeline_feasibility import ExpressionFeasibilityGate
from brain_research.domain.alpha_default_catalog import (
    BrainCatalog,
    CatalogField,
    CatalogOperator,
)
from brain_research.domain.models_core import utc_now
from brain_research.domain.models_research import (
    CanonicalHypothesisCard,
    FieldIntentBinding,
    FieldIntentMap,
    IntentMapStatus,
    MappingKind,
    ResearchClaim,
    ResearchHypothesis,
    ResearchPacket,
)


@pytest.fixture
def sample_catalog() -> BrainCatalog:
    return BrainCatalog(
        catalog_version="test-cat-153",
        fields=[
            CatalogField(
                name="sales",
                category="FUNDAMENTAL_BASIC",
                data_type="matrix",
                coverage=0.85,
                metadata_status="authoritative",
            ),
            CatalogField(
                name="returns",
                category="PRICE_VOLUME",
                data_type="matrix",
                coverage=0.99,
                metadata_status="authoritative",
            ),
            CatalogField(
                name="subindustry",
                category="GROUP",
                data_type="group",
                coverage=1.0,
                metadata_status="authoritative",
            ),
        ],
        operators=[
            CatalogOperator(
                name="rank",
                min_args=1,
                max_args=1,
                category="Cross Sectional",
                signature="rank(x)",
                metadata_status="authoritative",
            ),
            CatalogOperator(
                name="group_neutralize",
                min_args=2,
                max_args=2,
                category="Group",
                signature="group_neutralize(x,y)",
                metadata_status="authoritative",
            ),
            CatalogOperator(
                name="ts_decay_linear",
                min_args=2,
                max_args=2,
                category="Time Series",
                signature="ts_decay_linear(x,d)",
                metadata_status="authoritative",
            ),
        ],
    )


def test_unsupported_intents_do_not_block_expression_coverage(
    sample_catalog: BrainCatalog,
) -> None:
    """An expression covering the catalog-supported intents must NOT be blocked by missing unsupported intents."""
    packet = ResearchPacket(
        packet_id="pkt-153",
        title="Revenue with Unsupported Revision",
        hypothesis="Revenue with revision predicts returns",
        source_manifest=["arxiv:2301.0001"],
        claims=[
            ResearchClaim(
                claim_id="c-1",
                text="claim",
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
        hypothesis_id="hyp-153",
        statement=packet.hypothesis,
        target_intents=["sales", "unsupported_revision_velocity"],
    )

    card = CanonicalHypothesisCard.from_hypothesis(
        hyp,
        packet=packet,
        target_region="USA",
        target_universe="TOP3000",
        target_delay="1",
    )

    # sales is DIRECT (supported), unsupported_revision_velocity is UNSUPPORTED
    intent_map = FieldIntentMap(
        hypothesis_id=card.hypothesis_id,
        card_hash=card.card_hash,
        status=IntentMapStatus.PARTIAL,
        required_intents=["sales", "unsupported_revision_velocity"],
        covered_intents=["sales"],
        missing_intents=["unsupported_revision_velocity"],
        bindings=[
            FieldIntentBinding(
                intent="sales",
                selected_fields=["sales"],
                mapping_kind=MappingKind.DIRECT,
                metadata_authoritative=True,
            ),
            FieldIntentBinding(
                intent="unsupported_revision_velocity",
                selected_fields=[],
                mapping_kind=MappingKind.UNSUPPORTED,
            ),
        ],
    )

    gate = ExpressionFeasibilityGate(sample_catalog, mode="enforced")
    expr = "group_neutralize(ts_decay_linear(rank(sales), 10), subindustry)"

    result = gate.check(
        card,
        expr,
        field_intent_map=intent_map,
        packet=packet,
        external_simulation=True,
    )

    assert result.simulation_allowed, (
        f"Expected simulation_allowed=True, got reasons: {result.reasons}"
    )
    assert result.blocking_gate != "REQUIRED_INTENT_COVERAGE"


def test_missing_supported_intent_still_blocks(sample_catalog: BrainCatalog) -> None:
    """Missing an intent that IS supported by catalog must still be blocked by REQUIRED_INTENT_COVERAGE."""
    packet = ResearchPacket(
        packet_id="pkt-153-2",
        title="Revenue and Volatility",
        hypothesis="Revenue and volatility predict returns",
        source_manifest=["arxiv:2301.0001"],
        claims=[
            ResearchClaim(
                claim_id="c-2",
                text="claim 2",
                source_ids=["arxiv:2301.0001"],
                source_tier="academic",
                as_of=utc_now(),
                leakage_checked=True,
            )
        ],
        created_at=utc_now(),
        target_categories=["FUNDAMENTAL_BASIC", "PRICE_VOLUME"],
    )

    hyp2 = ResearchHypothesis(
        hypothesis_id="hyp-153-2",
        statement=packet.hypothesis,
        target_intents=["sales", "volatility", "unsupported_intent"],
    )

    card = CanonicalHypothesisCard.from_hypothesis(
        hyp2,
        packet=packet,
        target_region="USA",
        target_universe="TOP3000",
        target_delay="1",
    )

    # sales and volatility are supported; unsupported_intent is unsupported
    intent_map = FieldIntentMap(
        hypothesis_id=card.hypothesis_id,
        card_hash=card.card_hash,
        status=IntentMapStatus.PARTIAL,
        required_intents=["sales", "volatility", "unsupported_intent"],
        covered_intents=["sales", "volatility"],
        missing_intents=["unsupported_intent"],
        bindings=[
            FieldIntentBinding(
                intent="sales",
                selected_fields=["sales"],
                mapping_kind=MappingKind.DIRECT,
                metadata_authoritative=True,
            ),
            FieldIntentBinding(
                intent="volatility",
                selected_fields=["returns"],
                mapping_kind=MappingKind.APPROVED_PROXY,
                metadata_authoritative=True,
            ),
            FieldIntentBinding(
                intent="unsupported_intent",
                selected_fields=[],
                mapping_kind=MappingKind.UNSUPPORTED,
            ),
        ],
    )

    gate = ExpressionFeasibilityGate(sample_catalog, mode="enforced")
    # Expression only covers sales, missing supported intent volatility!
    expr = "group_neutralize(ts_decay_linear(rank(sales), 10), subindustry)"

    result = gate.check(
        card,
        expr,
        field_intent_map=intent_map,
        packet=packet,
        external_simulation=True,
    )

    assert not result.simulation_allowed
    assert result.blocking_gate == "REQUIRED_INTENT_COVERAGE"
    assert any(
        "EXPRESSION_MISSING_INTENTS" in r and "volatility" in r for r in result.reasons
    )
