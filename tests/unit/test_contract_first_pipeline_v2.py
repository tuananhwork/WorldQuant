from __future__ import annotations

import pytest

from brain_research.application.experiment_controller import ExperimentController
from brain_research.application.pipeline_cards import validate_card_parity
from brain_research.application.pipeline_contracts import ResearchSourceGate
from brain_research.application.pipeline_feasibility import ExpressionFeasibilityGate
from brain_research.application.pipeline_intent_mapper import FieldIntentMapper
from brain_research.domain.alpha_default_catalog import (
    BrainCatalog,
    CatalogField,
    CatalogOperator,
)
from brain_research.domain.models import AlphaCandidate
from brain_research.domain.models_core import utc_now
from brain_research.domain.models_research import (
    CanonicalHypothesisCard,
    ExpectedDirection,
    PipelineV2Mode,
    ResearchClaim,
    ResearchPacket,
    TransferabilityStatus,
)
from brain_research.domain.run_state import (
    GraphStateModel,
    make_terminal_summary,
    pipeline_mode_for_run,
)
from brain_research.llm_contracts.hypothesis import HypothesisFormulation


def _catalog() -> BrainCatalog:
    fields = [
        CatalogField(
            name="sentiment_score",
            category="NEWS_SENTIMENT",
            data_type="matrix",
            unit="dimensionless",
            is_event=False,
            supported_horizons=[1, 20],
            delay=1,
            coverage=0.95,
            scope=["USA:TOP3000"],
        ),
        CatalogField(
            name="bid_ask_spread",
            category="MICROSTRUCTURE_SHORT",
            data_type="event",
            unit="price",
            is_event=True,
            supported_horizons=[1],
            delay=1,
            coverage=0.90,
            scope=["USA:TOP3000"],
        ),
        CatalogField(
            name="subindustry",
            category="CLASSIFICATION",
            data_type="group",
            unit="Group",
            is_event=False,
            supported_horizons=[1],
            delay=1,
            coverage=1.0,
            scope=["USA:TOP3000"],
        ),
    ]
    operators = [
        CatalogOperator(
            name="multiply",
            category="Arithmetic",
            min_args=2,
            max_args=2,
            signature="multiply(x, y)",
        ),
        CatalogOperator(
            name="ts_rank",
            category="Time Series",
            min_args=2,
            max_args=2,
            signature="ts_rank(x, d)",
        ),
        CatalogOperator(
            name="rank",
            category="Cross Sectional",
            min_args=1,
            max_args=1,
            signature="rank(x)",
        ),
    ]
    return BrainCatalog(catalog_version="v2-test", fields=fields, operators=operators)


def _card() -> CanonicalHypothesisCard:
    return CanonicalHypothesisCard(
        hypothesis_id="hyp-v2",
        goal_id="goal-v2",
        lineage_id="lineage-v2",
        statement="Sentiment and spread predict cross-sectional returns",
        economic_mechanism="sentiment and liquidity information",
        expected_direction=ExpectedDirection.POSITIVE,
        holding_horizon_days=20,
        required_intents=["sentiment_score", "bid_ask_spread"],
        target_region="USA",
        target_universe="TOP3000",
        transferability_status=TransferabilityStatus.DIRECT,
        supporting_claim_ids=["claim-1"],
    )


def test_canonical_card_preserves_more_than_two_required_intents() -> None:
    packet = ResearchPacket(
        packet_id="packet-four-intents",
        source_manifest=["source-four"],
        claims=[
            ResearchClaim(
                claim_id="claim-four",
                text="All four concepts are causally relevant.",
                source_ids=["paper-four"],
                as_of=utc_now(),
                leakage_checked=True,
            )
        ],
        hypothesis="Four required concepts predict returns",
        target_intents=[
            "cash_flow",
            "enterprise_value",
            "market_beta",
            "systematic_risk",
        ],
        conditioning=[
            "cash_flow",
            "enterprise_value",
            "market_beta",
            "systematic_risk",
        ],
        created_at=utc_now(),
    )

    card = CanonicalHypothesisCard.from_hypothesis(
        {
            "hypothesis_id": "hyp-four",
            "lineage_id": "lineage-four",
            "statement": packet.hypothesis,
        },
        packet=packet,
    )

    assert card.required_intents == [
        "cash_flow",
        "enterprise_value",
        "market_beta",
        "systematic_risk",
    ]
    assert card.allowed_proxy_intents == []

    five_intents = [*packet.target_intents, "market_correlation"]
    fifth_card = CanonicalHypothesisCard.from_hypothesis(
        {
            "hypothesis_id": "hyp-five",
            "lineage_id": "lineage-five",
            "statement": packet.hypothesis,
            "required_intents": five_intents,
            "allowed_proxy_intents": ["approved_proxy"],
        },
        packet=packet,
    )
    assert fifth_card.required_intents == five_intents[:4]
    assert fifth_card.allowed_proxy_intents == ["approved_proxy", "market_correlation"]


def test_canonical_card_is_immutable_and_parity_is_strict() -> None:
    card = _card()
    assert len(card.card_hash) == 64
    with pytest.raises(Exception):
        card.statement = "changed"  # type: ignore[misc]
    formulation = HypothesisFormulation(
        title="same",
        statement=card.statement,
        rationale=card.economic_mechanism,
        expected_direction="positive",
        holding_horizon_days=20,
        supporting_claim_ids=["claim-1"],
    )
    assert validate_card_parity(card, structured_hypothesis=formulation).passed
    formulation = formulation.model_copy(update={"statement": "different mechanism"})
    assert not validate_card_parity(card, structured_hypothesis=formulation).passed


def test_card_does_not_treat_field_keywords_as_proxy_allowlist() -> None:
    packet = ResearchPacket(
        packet_id="packet-keywords",
        source_manifest=["source-1"],
        claims=[
            ResearchClaim(
                claim_id="claim-1",
                text="Sentiment information predicts equity returns.",
                source_ids=["paper-1"],
                as_of=utc_now(),
                leakage_checked=True,
            )
        ],
        hypothesis="Sentiment predicts equity returns",
        target_field_keywords=["volume", "sentiment"],
        created_at=utc_now(),
    )

    card = CanonicalHypothesisCard.from_hypothesis(
        {
            "hypothesis_id": "hyp-keywords",
            "lineage_id": "lineage-keywords",
            "statement": packet.hypothesis,
            "target_intents": ["sentiment_score"],
        },
        packet=packet,
    )

    assert card.allowed_proxy_intents == []


def test_source_gate_blocks_unresolved_claim_and_macro_only_evidence() -> None:
    card = _card()
    packet = ResearchPacket(
        packet_id="packet-v2",
        source_manifest=["source-1"],
        claims=[
            ResearchClaim(
                claim_id="claim-1",
                text="sentiment information predicts equity returns",
                source_ids=["fred-1"],
                source_tier="official-macro",
                as_of=utc_now(),
                leakage_checked=True,
            )
        ],
        hypothesis=card.statement,
        created_at=utc_now(),
    )
    result = ResearchSourceGate().evaluate(card, packet)
    assert result.status is TransferabilityStatus.NOT_TRANSFERABLE
    blocked = ResearchSourceGate().evaluate(
        card.model_copy(update={"supporting_claim_ids": ["missing"]}), packet
    )
    assert blocked.status is TransferabilityStatus.BLOCKED


def test_simulation_semantic_errors_block_partial_intent_dispatch() -> None:
    from brain_research.graph.nodes.simulation_nodes_support import (
        _simulation_semantic_errors,
    )

    catalog = _catalog()
    card_data = _card().model_dump(mode="json", exclude={"card_hash"})
    card_data["required_intents"] = ["sentiment_score", "cash_flow"]
    card = CanonicalHypothesisCard.model_validate(card_data)
    intent_map = FieldIntentMapper(catalog, mode=PipelineV2Mode.ENFORCED.value).map(
        card, regular_only=False
    )
    state = GraphStateModel(
        run_id="run-partial-dispatch",
        iteration_id="iteration-1",
        catalog=catalog,
        hypothesis_card=card,
        field_intent_map=intent_map,
        current_hypothesis=None,
        candidate=AlphaCandidate(
            candidate_id="candidate-partial",
            expression="rank(subindustry)",
            fingerprint="fp-partial",
            field_intents=[],
        ),
        simulation_settings={"region": "USA", "universe": "TOP3000", "delay": "1"},
    )

    errors = _simulation_semantic_errors(state)

    assert any(
        error.startswith("EXPRESSION_GATE:REQUIRED_INTENT_COVERAGE") for error in errors
    )


def test_intent_coverage_and_event_contract_block_before_simulation() -> None:
    catalog = _catalog()
    card = _card()
    intent_map = FieldIntentMapper(catalog, mode=PipelineV2Mode.ENFORCED.value).map(
        card, regular_only=False
    )
    assert intent_map.status.value == "SUPPORTED"
    gate = ExpressionFeasibilityGate(catalog, mode=PipelineV2Mode.ENFORCED.value)
    event_result = gate.check(
        card,
        "multiply(sentiment_score,bid_ask_spread)",
        field_intent_map=intent_map,
    )
    assert not event_result.simulation_allowed
    assert event_result.blocking_gate == "OPERATOR_OR_AST_CONTRACT"
    assert "EVENT" in " ".join(event_result.reasons)
    # Every required intent is mandatory before external simulation.
    partial = gate.check(card, "rank(sentiment_score)", field_intent_map=intent_map)
    assert not partial.simulation_allowed
    assert partial.blocking_gate == "REQUIRED_INTENT_COVERAGE"
    assert partial.status.value == "PARTIAL"
    assert "EXPRESSION_MISSING_INTENTS:bid_ask_spread" in partial.reasons

    # Zero intent: covering 0 intents is blocked
    missing = gate.check(card, "rank(returns)", field_intent_map=intent_map)
    assert not missing.simulation_allowed
    assert missing.blocking_gate == "REQUIRED_INTENT_COVERAGE"
    assert "EXPRESSION_MISSING_ALL_INTENTS" in missing.reasons


def test_controller_denominator_revision_and_low_metric_pivot() -> None:
    controller = ExperimentController()
    denominator = controller.decide(
        root_cause_code="DENOMINATOR_INSTABILITY",
        current_expression="divide(rank(sentiment_score),volatility)",
    )
    assert len(denominator.branches) == 1
    assert denominator.branches[0].proposed_expression == (
        "divide(rank(sentiment_score),volatility)"
    )
    assert not denominator.branches[0].parameters
    low = controller.decide(
        root_cause_code="LOW_SHARPE",
        history=[
            {"failure_context": {"failure_code": "LOW_SHARPE"}},
            {"failure_context": {"failure_code": "LOW_SHARPE"}},
        ],
        metrics={"sharpe": 0.1, "fitness": 0.1},
    )
    assert low.decision == "EXPLORATION_JUMP"
    assert low.recommended_next_actions
    assert not any("ts_zscore" in action for action in low.recommended_next_actions)
    assert low.simulate is False


def test_unknown_catalog_metadata_is_fail_closed_outside_shadow() -> None:
    unknown_catalog = BrainCatalog(
        catalog_version="unknown-metadata",
        fields=[CatalogField(name="sentiment_score", category="sentiment")],
        operators=[
            CatalogOperator(
                name="rank",
                min_args=1,
                max_args=1,
                category="Cross Sectional",
                signature="rank(x)",
            )
        ],
    )
    card_data = _card().model_dump(mode="json", exclude={"card_hash"})
    card_data.update(required_intents=["sentiment_score"], supporting_claim_ids=[])
    card = CanonicalHypothesisCard.model_validate(card_data)

    enforced_map = FieldIntentMapper(unknown_catalog, mode="enforced").map(card)
    assert enforced_map.status.value == "UNSUPPORTED_METADATA"
    enforced = ExpressionFeasibilityGate(unknown_catalog, mode="enforced").check(
        card, "rank(sentiment_score)", field_intent_map=enforced_map
    )
    shadow = ExpressionFeasibilityGate(unknown_catalog, mode="shadow").check(
        card, "rank(sentiment_score)", field_intent_map=enforced_map
    )
    assert not enforced.simulation_allowed
    assert shadow.simulation_allowed and shadow.shadow_only


def test_live_catalog_metadata_without_optional_units_is_usable_for_intent_mapping() -> (
    None
):
    catalog = BrainCatalog(
        catalog_version="live-rich-test",
        fields=[
            CatalogField(
                name="sentiment_score",
                category="News",
                description="Average composite sentiment for news stories",
                data_type="matrix",
                is_event=True,
                region="USA",
                universe="TOP3000",
                delay=1,
                coverage=1.0,
                date_coverage=1.0,
                metadata_status="authoritative",
            )
        ],
        operators=[
            CatalogOperator(
                name="rank",
                min_args=1,
                max_args=1,
                category="Cross Sectional",
                signature="rank(x)",
            )
        ],
    )
    card = _card().model_copy(
        update={"required_intents": ["sentiment_score"], "supporting_claim_ids": []}
    )

    result = FieldIntentMapper(catalog, mode="enforced").map(card)

    assert result.status.value == "UNSUPPORTED"
    assert result.missing_intents == ["sentiment_score"]


def test_news_event_matrix_does_not_displace_regular_sentiment_proxy() -> None:
    catalog = BrainCatalog(
        catalog_version="news-event-proxy",
        fields=[
            CatalogField(
                name="mean_composite_sentiment_score",
                category="News",
                data_type="matrix",
                is_event=True,
                region="USA",
                universe="TOP3000",
                delay=1,
                coverage=1.0,
                metadata_status="authoritative",
            ),
            CatalogField(
                name="snt_social_value",
                category="Social Media",
                data_type="matrix",
                is_event=False,
                region="USA",
                universe="TOP3000",
                delay=1,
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
            )
        ],
    )
    card = _card().model_copy(
        update={
            "required_intents": ["sentiment_score"],
            "target_categories": ["News"],
            "supporting_claim_ids": [],
        }
    )

    result = FieldIntentMapper(
        catalog,
        mode="enforced",
        intent_hints={
            "sentiment_score": ["mean_composite_sentiment_score", "snt_social_value"]
        },
    ).map(card)

    assert result.bindings[0].selected_fields == ["snt_social_value"]


def test_legacy_state_defaults_and_terminal_summary_preserve_lineage() -> None:
    legacy = GraphStateModel.from_state({"run_id": "legacy-run"})
    assert legacy.pipeline_v2_mode is PipelineV2Mode.ENFORCED
    state = legacy.model_copy(update={"hypothesis_card": _card()})
    summary = make_terminal_summary(
        state,
        terminal_gate="expression_agent",
        terminal_reason="catalog metadata unknown",
        simulation_attempted=False,
        candidate_disposition="BLOCKED",
    )
    assert summary.card_hash == state.hypothesis_card.card_hash
    assert summary.hypothesis_id == state.hypothesis_card.hypothesis_id


def test_rollout_mode_is_explicit_and_canary_is_deterministic() -> None:
    assert pipeline_mode_for_run("run-enforced", "enforced") is PipelineV2Mode.ENFORCED
    first = pipeline_mode_for_run("run-canary", "canary")
    second = pipeline_mode_for_run("run-canary", "canary")
    assert first is second


def test_controller_retry_and_saturation_caps_are_configurable() -> None:
    history = [{"failure_context": {"failure_code": "OPERATOR_CONTRACT"}}]
    default = ExperimentController().decide(
        root_cause_code="OPERATOR_CONTRACT", history=history
    )
    relaxed = ExperimentController(max_contract_fix_retries=2).decide(
        root_cause_code="OPERATOR_CONTRACT", history=history
    )
    assert default.decision == "BLOCK_CANDIDATE"
    assert relaxed.decision == "RETRY_CONTRACT_FIX"

    patient = ExperimentController(max_saturation_rounds=3).decide(
        root_cause_code="SEMANTIC_DUPLICATE", history=history * 0
    )
    assert patient.decision == "EXPLORATION_JUMP"
    assert patient.stop is False
