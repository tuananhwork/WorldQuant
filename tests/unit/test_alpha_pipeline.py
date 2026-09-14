"""Unit tests for catalog validation, generation contracts, and evaluation."""

from __future__ import annotations

from datetime import datetime, timezone

import httpx
import pytest

from brain_research.agents.alpha_agent import AlphaAgent
from brain_research.application.generation import AlphaGenerator, GeneratedAlphaBatch
from brain_research.application.llm import OpenAICompatibleClient, _parse_json_content
from brain_research.config import Settings
from brain_research.domain.alpha import (
    BrainCatalog,
    CatalogField,
    CatalogOperator,
    ExpressionCompiler,
    default_catalog,
)
from brain_research.domain.evaluation import EvaluationPolicy, evaluate_simulation
from brain_research.domain.models import ResearchClaim, ResearchPacket


def test_expression_compiler_caches_validation_and_tokens():
    ExpressionCompiler.clear_cache()
    compiler = ExpressionCompiler(default_catalog())
    expr = "rank(ts_mean(close - open, 10))"

    val1 = compiler.validate(expr)
    assert val1.valid
    assert val1.referenced_fields == ["close", "open"]

    # Repeated validation of identical expression hits the cache
    val2 = compiler.validate(expr)
    assert val2.valid
    assert val1 == val2

    # Clear cache and re-validate
    ExpressionCompiler.clear_cache()
    val3 = compiler.validate(expr)
    assert val3.valid


def test_expression_compiler_accepts_catalog_expression_and_rejects_unknowns():
    compiler = ExpressionCompiler(default_catalog())

    valid = compiler.validate("rank( ts_mean(close, 20) )")
    invalid = compiler.validate("rank(secret_field)")

    assert valid.valid
    assert valid.referenced_fields == ["close"]
    assert invalid.valid is False
    assert "secret_field" in invalid.errors[0]


def test_expression_compiler_rejects_incompatible_units_for_field_operands():
    from brain_research.domain.alpha import BrainCatalog, CatalogField, CatalogOperator

    catalog = BrainCatalog(
        catalog_version="units-aware-red-1",
        fields=[
            CatalogField(name="close", category="price", unit="USD"),
            CatalogField(name="volume", category="volume", unit="shares"),
            CatalogField(name="open", category="price"),
        ],
        operators=[
            CatalogOperator(name="add", min_args=2, max_args=2),
            CatalogOperator(name="rank", min_args=1, max_args=1),
        ],
    )

    # Conflicting physical units are rejected with UNIT_INCOMPATIBLE
    val_incompat = ExpressionCompiler(catalog).validate("add(close, volume)")
    assert val_incompat.valid is False
    assert val_incompat.error_details[0].rule_code == "UNIT_INCOMPATIBLE"

    # Continuous fields with unspecified units (None, None) are permitted under scalable inference
    val_unspec = ExpressionCompiler(catalog).validate("add(rank(close), rank(open))")
    assert val_unspec.valid is True


def test_default_add_subtract_use_equal_known_units_without_price_contract():
    catalog = default_catalog()
    compiler = ExpressionCompiler(catalog)

    assert compiler.validate("add(group_zscore(sales, subindustry), group_scale(returns, subindustry))").valid
    price_epsilon = compiler.validate("add(close, 0.001)")
    assert price_epsilon.valid is False
    assert price_epsilon.error_details[0].rule_code == "UNIT_INCOMPATIBLE"
    assert catalog.operator_map["add"].input_units == []
    assert catalog.operator_map["subtract"].input_units == []


def test_candidate_validation_helper_fails_closed_without_catalog():
    from brain_research.domain.unit_validation import candidate_validation_errors

    assert candidate_validation_errors("rank(close)", None) == [
        "unit/catalog metadata unavailable before external simulation"
    ]
    assert candidate_validation_errors("rank(close)", default_catalog()) == []


def test_expression_compiler_accepts_explicit_dimensionless_addition_and_literal_only():
    from brain_research.domain.alpha import BrainCatalog, CatalogField, CatalogOperator

    catalog = BrainCatalog(
        catalog_version="units-aware-green-1",
        fields=[CatalogField(name="close", category="price", unit="price")],
        operators=[
            CatalogOperator(name="add", min_args=2, max_args=2, output_unit="dimensionless", input_units=["dimensionless", "dimensionless"]),
            CatalogOperator(name="rank", min_args=1, max_args=1, output_unit="dimensionless"),
        ],
    )

    compiler = ExpressionCompiler(catalog)
    assert compiler.validate("add(rank(close), 1)").valid
    assert compiler.validate("add(1, 2)").valid


def test_expression_compiler_rejects_nested_unknown_unit_in_add():
    from brain_research.domain.alpha import BrainCatalog, CatalogField, CatalogOperator

    catalog = BrainCatalog(
        catalog_version="units-aware-red-2",
        fields=[CatalogField(name="close", category="price")],
        operators=[
            CatalogOperator(name="add", min_args=2, max_args=2),
            CatalogOperator(name="rank", min_args=1, max_args=1),
        ],
    )

    validation = ExpressionCompiler(catalog).validate("add(add(close, 1), 2)")
    assert validation.valid is False
    assert validation.error_details[0].rule_code == "UNIT_UNKNOWN"


def test_expression_compiler_rejects_numeric_literal_mixed_with_unknown_unit_nested():
    from brain_research.domain.alpha import BrainCatalog, CatalogField, CatalogOperator

    catalog = BrainCatalog(
        catalog_version="units-red-v1",
        fields=[CatalogField(name="price_signal", category="price")],
        operators=[
            CatalogOperator(name="add", min_args=2, max_args=2),
            CatalogOperator(name="divide", min_args=2, max_args=2),
        ],
    )
    validation = ExpressionCompiler(catalog).validate("divide(price_signal, add(price_signal, 0.001))")

    assert validation.valid is False
    assert any(detail.rule_code == "UNIT_UNKNOWN" for detail in validation.error_details)


def test_expression_compiler_rejects_numeric_arithmetic_nested_in_add():
    from brain_research.domain.alpha import BrainCatalog, CatalogField, CatalogOperator

    catalog = BrainCatalog(
        catalog_version="units-red-v4",
        fields=[CatalogField(name="close", category="price")],
        operators=[CatalogOperator(name="add", min_args=2, max_args=2)],
    )
    validation = ExpressionCompiler(catalog).validate("add(close, 1+2)")

    assert validation.valid is False
    assert validation.error_details[0].rule_code == "UNIT_UNKNOWN"


def test_expression_compiler_rejects_signed_numeric_nested_in_subtract():
    from brain_research.domain.alpha import BrainCatalog, CatalogField, CatalogOperator

    catalog = BrainCatalog(
        catalog_version="units-red-v5",
        fields=[CatalogField(name="close", category="price")],
        operators=[CatalogOperator(name="subtract", min_args=2, max_args=2)],
    )
    validation = ExpressionCompiler(catalog).validate("subtract(close, -1)")

    assert validation.valid is False
    assert validation.error_details[0].rule_code == "UNIT_UNKNOWN"


def test_expression_compiler_rejects_literal_with_unconfirmed_rank_unit():
    from brain_research.domain.alpha import BrainCatalog, CatalogField, CatalogOperator

    catalog = BrainCatalog(
        catalog_version="units-red-v6",
        fields=[CatalogField(name="close", category="price")],
        operators=[
            CatalogOperator(name="add", min_args=2, max_args=2),
            CatalogOperator(name="rank", min_args=1, max_args=1),
        ],
    )
    validation = ExpressionCompiler(catalog).validate("add(rank(close), 1)")

    assert validation.valid is False
    assert validation.error_details[0].rule_code == "UNIT_UNKNOWN"


def test_expression_compiler_rejects_literal_one_subtracted_from_expression():
    from brain_research.domain.alpha import BrainCatalog, CatalogField, CatalogOperator

    catalog = BrainCatalog(
        catalog_version="units-red-v2",
        fields=[CatalogField(name="close", category="price")],
        operators=[
            CatalogOperator(name="subtract", min_args=2, max_args=2),
            CatalogOperator(name="divide", min_args=2, max_args=2),
        ],
    )
    validation = ExpressionCompiler(catalog).validate("subtract(1, divide(close, close))")

    assert validation.valid is False
    assert validation.error_details[0].rule_code == "UNIT_UNKNOWN"


def test_expression_compiler_keeps_dimensionless_literal_operation_valid():
    from brain_research.domain.alpha import BrainCatalog, CatalogField, CatalogOperator

    catalog = BrainCatalog(
        catalog_version="units-red-v3",
        fields=[CatalogField(name="close", category="price")],
        operators=[CatalogOperator(name="rank", min_args=1, max_args=1)],
    )

    validation = ExpressionCompiler(catalog).validate("rank(close)")

    assert validation.valid


def test_expression_compiler_detects_static_division_by_zero():
    compiler = ExpressionCompiler(default_catalog())

    div_zero1 = compiler.validate("close / 0")
    div_zero2 = compiler.validate("close / 0.0")

    assert div_zero1.valid is False
    assert "static division by zero detected" in div_zero1.errors
    assert div_zero2.valid is False
    assert "static division by zero detected" in div_zero2.errors


def test_expression_compiler_accepts_official_group_rank_shape():
    compiler = ExpressionCompiler(default_catalog())

    validation = compiler.validate("-group_rank(close-open, subindustry)")

    assert validation.valid
    assert validation.referenced_fields == ["close", "open", "subindustry"]
    assert validation.referenced_operators == ["group_rank"]


def test_expression_fingerprint_is_stable():
    compiler = ExpressionCompiler(default_catalog())
    first = compiler.compile(candidate_id="one", expression="rank(close)")
    second = compiler.compile(candidate_id="two", expression="rank( close )")

    assert first.fingerprint == second.fingerprint
    assert second.expression == "rank(close)"
    assert first.status == "STATIC_VALID"


def test_alpha_agent_bounded_multi_hop_mutation():
    class Generator:
        def generate(self, _packet):
            raise AssertionError("mutation must not call the LLM")

    cat = default_catalog()
    candidate = ExpressionCompiler(cat).compile(
        candidate_id="candidate-mutation",
        expression="rank(close)",
        lineage=["packet-1"],
    )
    agent = AlphaAgent(Generator(), catalog=cat)

    # Hop 1
    hop1 = agent.mutate(
        candidate,
        rejection_reasons=["THRESHOLD_FAILED:test.sharpe"],
        max_mutation_depth=2,
    )
    assert len(hop1) > 0
    assert all(any("mutation-hop-1" in x for x in item.lineage) for item in hop1)

    # Hop 2 (multi-hop mutation permitted within max_mutation_depth=2)
    hop2 = agent.mutate(
        hop1[0],
        rejection_reasons=["HIGH_TURNOVER"],
        max_mutation_depth=2,
    )
    assert len(hop2) > 0
    assert all(any("mutation-hop-2" in x for x in item.lineage) for item in hop2)

    # Hop 3 (blocked at depth 2)
    hop3 = agent.mutate(
        hop2[0],
        rejection_reasons=["HIGH_TURNOVER"],
        max_mutation_depth=2,
    )
    assert hop3 == []


def test_evaluation_policy_reports_missing_and_failed_metrics():
    decision = evaluate_simulation(
        candidate_id="candidate",
        metrics={"sharpe": 0.2, "turnover": 0.8},
        policy=EvaluationPolicy(
            version="eval-v1",
            min_sharpe=1.0,
            max_turnover=0.5,
            require_metrics=["fitness"],
        ),
    )

    assert decision.passed is False
    assert decision.rejection_reasons == [
        "MISSING_METRIC:fitness",
        "THRESHOLD_FAILED:sharpe",
        "THRESHOLD_FAILED:turnover",
    ]


def test_evaluation_rejects_inferior_worldquant_result_and_ui_metrics():
    decision = evaluate_simulation(
        candidate_id="candidate",
        metrics={"sharpe": 2.0, "fitness": 2.0},
        metrics_source="worldquant_api",
        quality_grade="INFERIOR",
        checks=[{"name": "LOW_SHARPE", "result": "FAIL"}],
        policy=EvaluationPolicy(
            version="eval-v1",
            require_metrics=["sharpe", "fitness"],
        ),
    )

    assert decision.passed is False
    assert decision.rejection_reasons == [
        "REJECTED_GRADE:INFERIOR",
        "WQ_CHECK_FAILED:LOW_SHARPE",
    ]

    non_authoritative = evaluate_simulation(
        candidate_id="candidate",
        metrics={"sharpe": 2.0, "fitness": 2.0},
        metrics_source="ui",
        policy=EvaluationPolicy(version="eval-v1", require_authoritative_metrics=True),
    )
    assert non_authoritative.rejection_reasons == ["NON_AUTHORITATIVE_METRICS"]


def test_evaluation_applies_holdout_robustness_policy():
    decision = evaluate_simulation(
        candidate_id="candidate",
        metrics={"sharpe": 1.5, "fitness": 1.2},
        metric_sets={
            "train": {"sharpe": 1.5, "fitness": 1.2},
            "test": {"sharpe": 0.2, "fitness": 0.1},
        },
        metrics_source="worldquant_api",
        policy=EvaluationPolicy(
            version="eval-robust",
            min_test_sharpe=0.5,
            min_test_fitness=0.5,
            max_train_test_sharpe_gap=0.5,
            require_metric_sets=["train", "test"],
            require_authoritative_metrics=True,
        ),
    )

    assert decision.passed is False
    assert "THRESHOLD_FAILED:test.sharpe" in decision.rejection_reasons
    assert "THRESHOLD_FAILED:test.fitness" in decision.rejection_reasons
    assert "THRESHOLD_FAILED:train_test.sharpe_gap" in decision.rejection_reasons


def test_evaluation_rejects_empty_required_metric_set():
    decision = evaluate_simulation(
        candidate_id="candidate",
        metrics={"sharpe": 1.0, "fitness": 1.0},
        metric_sets={"train": {"sharpe": 1.0}, "test": {}},
        policy=EvaluationPolicy(
            version="eval-missing-split",
            require_metric_sets=["train", "test"],
        ),
    )

    assert decision.passed is False
    assert "MISSING_METRIC_SET:test" in decision.rejection_reasons


def test_structured_generation_compiles_only_valid_candidates(monkeypatch):
    settings = Settings(llm_api_key="test-key")
    client = OpenAICompatibleClient(settings)

    def fake_complete_json(**_: object) -> GeneratedAlphaBatch:
        return GeneratedAlphaBatch(
            hypothesis="Price trend",
            expressions=["rank(close)", "rank(close)", "rank(secret_field)"],
        )

    monkeypatch.setattr(client, "complete_json", fake_complete_json)
    packet = ResearchPacket(
        packet_id="packet",
        source_manifest=["hash"],
        claims=[
            ResearchClaim(
                claim_id="claim",
                text="Price trend claim",
                source_ids=["source"],
                as_of=datetime.now(timezone.utc),
                leakage_checked=True,
            )
        ],
        hypothesis="Price trend",
        created_at=datetime.now(timezone.utc),
    )

    result = AlphaGenerator(client=client, catalog=default_catalog()).generate(packet)

    assert len(result.candidates) == 1
    assert len(result.prompt_hash) == 64
    assert result.rejected_expressions == ["rank(close)", "rank(secret_field)"]
    client.close()


def test_generation_context_includes_fields_bound_to_required_intents(monkeypatch):
    """The expression LLM must receive the authoritative fields selected by the card."""
    from brain_research.application.pipeline_contracts import FieldIntentMapper
    from brain_research.domain.models import (
        CanonicalHypothesisCard,
        ExpectedDirection,
    )

    settings = Settings(llm_api_key="test-key")
    client = OpenAICompatibleClient(settings)
    captured_user_prompt: list[str] = []

    def fake_complete_json(*, user: str, **_: object) -> GeneratedAlphaBatch:
        captured_user_prompt.append(user)
        return GeneratedAlphaBatch(
            hypothesis="Required mapped fields",
            expressions=["multiply(snt_social_value,analyst_revision_rank_derivative)"],
        )

    monkeypatch.setattr(client, "complete_json", fake_complete_json)
    catalog = BrainCatalog(
        catalog_version="intent-fields",
        fields=[
            CatalogField(
                name="snt_social_value",
                category="Social Media",
                description="Regular matrix sentiment score.",
                data_type="matrix",
                is_event=False,
                region="USA",
                universe="TOP3000",
                delay=1,
                coverage=1.0,
                metadata_status="authoritative",
            ),
            CatalogField(
                name="analyst_revision_rank_derivative",
                category="Model",
                description="Regular matrix momentum score.",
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
                name="multiply",
                category="Arithmetic",
                min_args=2,
                max_args=2,
                signature="multiply(x, y)",
            )
        ],
    )
    packet = ResearchPacket(
        packet_id="packet-intent-fields",
        source_manifest=["hash"],
        claims=[
            ResearchClaim(
                claim_id="claim-1",
                text="Sentiment and momentum predict returns.",
                source_ids=["source-1"],
                as_of=datetime.now(timezone.utc),
                leakage_checked=True,
            )
        ],
        hypothesis="Sentiment and momentum predict returns",
        created_at=datetime.now(timezone.utc),
    )
    card = CanonicalHypothesisCard(
        hypothesis_id="hyp-intent-fields",
        goal_id="goal-intent-fields",
        lineage_id="lineage-intent-fields",
        statement=packet.hypothesis,
        economic_mechanism="sentiment and momentum information",
        expected_direction=ExpectedDirection.POSITIVE,
        holding_horizon_days=20,
        required_intents=["sentiment_score", "momentum"],
        target_region="USA",
        target_universe="TOP3000",
        supporting_claim_ids=[],
    )
    intent_map = FieldIntentMapper(catalog, mode="shadow").map(card)

    result = AlphaGenerator(client=client, catalog=catalog).generate(
        packet,
        region="USA",
        delay=1,
        universe="TOP3000",
        target_keywords=["sentiment_score", "momentum"],
        target_categories=["News", "Model"],
        canonical_hypothesis_card=card,
        field_intent_map=intent_map,
        pipeline_v2_mode="shadow",
    )

    assert result.candidates
    assert "snt_social_value" in captured_user_prompt[0]
    assert "analyst_revision_rank_derivative" in captured_user_prompt[0]
    client.close()


def test_catalog_fallback_preserves_all_required_intent_fields():
    from brain_research.application.generation import _catalog_fallback_expressions

    catalog = BrainCatalog(
        catalog_version="intent-fallback",
        fields=[
            CatalogField(name="sentiment_score", category="News", data_type="matrix"),
            CatalogField(name="momentum", category="Model", data_type="matrix"),
            CatalogField(name="returns", category="Price Volume", data_type="matrix"),
        ],
        operators=[
            CatalogOperator(
                name="multiply",
                category="Arithmetic",
                min_args=2,
                max_args=2,
                signature="multiply(x, y)",
            )
        ],
    )

    fallbacks = _catalog_fallback_expressions(
        catalog,
        limit=1,
        required_fields=["sentiment_score", "momentum", "returns"],
    )

    assert fallbacks
    assert all(field in fallbacks[0] for field in ["sentiment_score", "momentum", "returns"])


def test_catalog_fallback_batch_keeps_semantic_contract_across_variants():
    from brain_research.application.generation import _catalog_fallback_expressions

    catalog = BrainCatalog(
        catalog_version="intent-fallback-batch",
        fields=[
            CatalogField(name=name, category="Model", data_type="matrix")
            for name in ["sentiment_score", "momentum", "returns"]
        ],
        operators=[
            CatalogOperator(name="add", category="Arithmetic", min_args=2, max_args=2, signature="add(x, y)"),
            CatalogOperator(name="multiply", category="Arithmetic", min_args=2, max_args=2, signature="multiply(x, y)"),
            CatalogOperator(name="rank", category="Cross Sectional", min_args=1, max_args=1, signature="rank(x)"),
            CatalogOperator(name="reverse", category="Transformational", min_args=1, max_args=1, signature="reverse(x)"),
            CatalogOperator(name="zscore", category="Cross Sectional", min_args=1, max_args=1, signature="zscore(x)"),
        ],
    )

    fallbacks = _catalog_fallback_expressions(
        catalog,
        limit=4,
        required_fields=["sentiment_score", "momentum", "returns"],
    )

    assert len(fallbacks) == 4
    assert len(set(fallbacks)) == 4
    assert all(
        all(field in expression for field in ["sentiment_score", "momentum", "returns"])
        for expression in fallbacks
    )

    next_fallbacks = _catalog_fallback_expressions(
        catalog,
        limit=1,
        required_fields=["sentiment_score", "momentum", "returns"],
        excluded_expressions=fallbacks,
    )
    assert next_fallbacks
    assert all(field in next_fallbacks[0] for field in ["sentiment_score", "momentum", "returns"])


def test_catalog_fallback_multifield_novelty_survives_bounded_history():
    from brain_research.application.generation import _catalog_fallback_expressions

    catalog = BrainCatalog(
        catalog_version="bounded-multifield-novelty",
        fields=[
            CatalogField(name="quality_signal", category="FUNDAMENTAL", data_type="matrix"),
            CatalogField(name="growth_signal", category="FUNDAMENTAL", data_type="matrix"),
            CatalogField(name="sector", category="CLASSIFICATION", data_type="group"),
            CatalogField(name="industry", category="CLASSIFICATION", data_type="group"),
        ],
        operators=[
            CatalogOperator(name="add", category="Arithmetic", min_args=2, max_args=2, signature="add(x, y)"),
            CatalogOperator(
                name="multiply", category="Arithmetic", min_args=2, max_args=2, signature="multiply(x, y)"
            ),
            CatalogOperator(
                name="subtract", category="Arithmetic", min_args=2, max_args=2, signature="subtract(x, y)"
            ),
            CatalogOperator(name="rank", category="Cross Sectional", min_args=1, max_args=1, signature="rank(x)"),
            CatalogOperator(
                name="zscore", category="Cross Sectional", min_args=1, max_args=1, signature="zscore(x)"
            ),
            CatalogOperator(
                name="ts_mean", category="Time Series", min_args=2, max_args=2, signature="ts_mean(x, d)"
            ),
            CatalogOperator(
                name="group_neutralize",
                category="Group",
                min_args=2,
                max_args=2,
                signature="group_neutralize(x, group)",
            ),
            CatalogOperator(
                name="group_rank",
                category="Group",
                min_args=2,
                max_args=2,
                signature="group_rank(x, group)",
            ),
        ],
    )
    required_fields = ["quality_signal", "growth_signal"]
    compiler = ExpressionCompiler(catalog)

    historical = _catalog_fallback_expressions(
        catalog,
        limit=24,
        required_fields=required_fields,
    )
    novel = _catalog_fallback_expressions(
        catalog,
        limit=8,
        required_fields=required_fields,
        excluded_expressions=historical,
    )

    assert len(historical) == 24
    assert novel
    assert set(novel).isdisjoint(historical)
    assert all(compiler.validate(expression).valid for expression in novel)
    assert all(all(field in expression for field in required_fields) for expression in novel)
    assert any("industry" in expression for expression in novel)


def test_enforced_generation_admits_parsimonious_candidate_covering_partial_intent(monkeypatch):
    from brain_research.application.pipeline_contracts import FieldIntentMapper
    from brain_research.domain.models import (
        CanonicalHypothesisCard,
        ExpectedDirection,
        TransferabilityStatus,
    )

    settings = Settings(llm_api_key="test-key")
    client = OpenAICompatibleClient(settings)
    monkeypatch.setattr(
        client,
        "complete_json",
        lambda **_: GeneratedAlphaBatch(
            hypothesis="Parsimonious provider batch",
            expressions=["rank(sentiment_score)"],
        ),
    )
    catalog = BrainCatalog(
        catalog_version="semantic-fallback",
        fields=[
            CatalogField(
                name=name,
                category=category,
                data_type="matrix",
                is_event=False,
                region="USA",
                universe="TOP3000",
                delay=1,
                coverage=1.0,
                metadata_status="authoritative",
            )
            for name, category in [
                ("sentiment_score", "News"),
                ("momentum", "Model"),
                ("returns", "Price Volume"),
            ]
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
    packet = ResearchPacket(
        packet_id="packet-semantic-fallback",
        source_manifest=["hash"],
        claims=[
            ResearchClaim(
                claim_id="claim-1",
                text="Sentiment, momentum, and returns evidence.",
                source_ids=["source-1"],
                as_of=datetime.now(timezone.utc),
                leakage_checked=True,
            )
        ],
        hypothesis="Sentiment, momentum, and returns predict equities.",
        created_at=datetime.now(timezone.utc),
    )
    card = CanonicalHypothesisCard(
        hypothesis_id="hyp-semantic-fallback",
        goal_id="goal-semantic-fallback",
        lineage_id="lineage-semantic-fallback",
        statement=packet.hypothesis,
        economic_mechanism="sentiment momentum returns information",
        expected_direction=ExpectedDirection.POSITIVE,
        holding_horizon_days=5,
        required_intents=["sentiment_score", "momentum", "returns"],
        target_region="USA",
        target_universe="TOP3000",
        supporting_claim_ids=["claim-1"],
        transferability_status=TransferabilityStatus.DIRECT,
    )
    intent_map = FieldIntentMapper(catalog, mode="enforced").map(card)

    result = AlphaGenerator(client=client, catalog=catalog).generate(
        packet,
        region="USA",
        delay=1,
        universe="TOP3000",
        target_keywords=["sentiment_score", "momentum", "returns"],
        target_categories=["News", "Model", "Price Volume"],
        canonical_hypothesis_card=card,
        field_intent_map=intent_map,
        pipeline_v2_mode="enforced",
    )

    assert result.candidates
    assert result.candidates[0].expression == "rank(sentiment_score)"
    client.close()


def test_enforced_generation_replaces_zero_intent_batch_with_semantic_fallback(monkeypatch):
    from brain_research.application.pipeline_contracts import FieldIntentMapper
    from brain_research.domain.models import (
        CanonicalHypothesisCard,
        ExpectedDirection,
        TransferabilityStatus,
    )

    settings = Settings(llm_api_key="test-key")
    client = OpenAICompatibleClient(settings)
    monkeypatch.setattr(
        client,
        "complete_json",
        lambda **_: GeneratedAlphaBatch(
            hypothesis="Zero intent provider batch",
            expressions=["rank(add(1, 1))"],
        ),
    )
    catalog = BrainCatalog(
        catalog_version="semantic-fallback-zero",
        fields=[
            CatalogField(
                name=name,
                category=category,
                data_type="matrix",
                is_event=False,
                region="USA",
                universe="TOP3000",
                delay=1,
                coverage=1.0,
                metadata_status="authoritative",
            )
            for name, category in [
                ("sentiment_score", "News"),
                ("momentum", "Model"),
                ("returns", "Price Volume"),
            ]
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
    packet = ResearchPacket(
        packet_id="packet-semantic-fallback-zero",
        source_manifest=["hash"],
        claims=[
            ResearchClaim(
                claim_id="claim-1",
                text="Sentiment, momentum, and returns evidence.",
                source_ids=["source-1"],
                as_of=datetime.now(timezone.utc),
                leakage_checked=True,
            )
        ],
        hypothesis="Sentiment, momentum, and returns predict equities.",
        created_at=datetime.now(timezone.utc),
    )
    card = CanonicalHypothesisCard(
        hypothesis_id="hyp-semantic-fallback-zero",
        goal_id="goal-semantic-fallback-zero",
        lineage_id="lineage-semantic-fallback-zero",
        statement=packet.hypothesis,
        economic_mechanism="sentiment momentum returns information",
        expected_direction=ExpectedDirection.POSITIVE,
        holding_horizon_days=5,
        required_intents=["sentiment_score", "momentum", "returns"],
        target_region="USA",
        target_universe="TOP3000",
        supporting_claim_ids=["claim-1"],
        transferability_status=TransferabilityStatus.DIRECT,
    )
    intent_map = FieldIntentMapper(catalog, mode="enforced").map(card)

    result = AlphaGenerator(client=client, catalog=catalog).generate(
        packet,
        region="USA",
        delay=1,
        universe="TOP3000",
        target_keywords=["sentiment_score", "momentum", "returns"],
        target_categories=["News", "Model", "Price Volume"],
        canonical_hypothesis_card=card,
        field_intent_map=intent_map,
        pipeline_v2_mode="enforced",
    )

    assert result.candidates
    assert all(field in result.candidates[0].expression for field in ["sentiment_score", "momentum", "returns"])
    client.close()


def test_alpha_generator_incorporates_prior_feedback_and_subsets_fields(monkeypatch):
    settings = Settings(llm_api_key="test-key")
    client = OpenAICompatibleClient(settings)
    captured_user_prompt: list[str] = []

    def fake_complete_json(*, user: str, **_: object) -> GeneratedAlphaBatch:
        captured_user_prompt.append(user)
        return GeneratedAlphaBatch(
            hypothesis="Momentum signal with decay",
            expressions=["ts_decay_linear(rank(close), 5)"],
        )

    monkeypatch.setattr(client, "complete_json", fake_complete_json)
    packet = ResearchPacket(
        packet_id="packet-feedback",
        source_manifest=["hash"],
        claims=[
            ResearchClaim(
                claim_id="claim-1",
                text="Momentum claim referencing volume and close",
                source_ids=["src-1"],
                as_of=datetime.now(timezone.utc),
                leakage_checked=True,
            )
        ],
        hypothesis="Momentum with decay",
        created_at=datetime.now(timezone.utc),
    )

    from brain_research.domain.models import (
        AlphaCandidate,
        CandidateExperiment,
        EvaluationDecision,
        ExecutionMode,
        ExternalOperationStatus,
        SimulationResult,
    )

    prior_cand = AlphaCandidate(
        candidate_id="cand-old",
        expression="subtract(close, open)",
        fingerprint="fp-old",
    )
    prior_sim = SimulationResult(
        operation_key="op-old",
        candidate_id="cand-old",
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.REAL,
        metrics={"sharpe": 1.82, "turnover": 1.26, "fitness": 0.48},
    )
    prior_eval = EvaluationDecision(
        candidate_id="cand-old",
        policy_version="eval-v2",
        passed=False,
        rejection_reasons=["WQ_CHECK_FAILED:HIGH_TURNOVER"],
    )
    prior_exp = CandidateExperiment(
        candidate=prior_cand,
        simulation=prior_sim,
        evaluation=prior_eval,
    )

    generator = AlphaGenerator(client=client, catalog=default_catalog())
    result = generator.generate(packet, mode="exploitation", parent_candidate=prior_exp)

    assert len(captured_user_prompt) == 1
    prompt_text = captured_user_prompt[0]
    assert "BAND 2 EXPLOITATION TELEMETRY" in prompt_text
    assert "Parent Structural Fingerprint:" in prompt_text
    assert "subtract(close, open)" not in prompt_text
    assert "Turnover=1.26" in prompt_text
    assert "Sharpe=1.82" in prompt_text
    assert len(result.candidates) == 1
    client.close()


def test_alpha_generator_summarizes_failed_prior_experiments_concisely() -> None:
    from brain_research.application.generation import _build_prior_feedback
    from brain_research.domain.models import (
        AlphaCandidate,
        CandidateExperiment,
        ExecutionMode,
        ExternalOperationStatus,
        SimulationResult,
    )

    failed_cand = AlphaCandidate(
        candidate_id="cand-fail",
        expression="rank(unknown_field)",
        fingerprint="fp-fail",
    )
    failed_sim = SimulationResult(
        operation_key="op-fail",
        candidate_id="cand-fail",
        status=ExternalOperationStatus.FAILED,
        execution_mode=ExecutionMode.REAL,
        error_code="INVALID_OPERATOR_ARGUMENT",
    )
    failed_exp = CandidateExperiment(
        candidate=failed_cand,
        simulation=failed_sim,
        rejection_reasons=["INVALID_OPERATOR_ARGUMENT"],
    )

    feedback_text = _build_prior_feedback(prior_experiments=[failed_exp])
    assert "- [FAILED - INVALID_OPERATOR_ARGUMENT" in feedback_text
    assert "Prior signal" in feedback_text


def test_alpha_agent_dynamic_mutations_for_high_turnover_and_concentrated_weight():
    compiler = ExpressionCompiler(default_catalog())
    candidate = compiler.compile(
        candidate_id="cand-base",
        expression="rank(close)",
    )
    agent = AlphaAgent(
        generator=AlphaGenerator(
            client=OpenAICompatibleClient(Settings(llm_api_key="k")),
            catalog=default_catalog(),
        ),
        catalog=default_catalog(),
    )

    # 1. Turnover error triggers smoothing mutations
    turnover_mutations = agent.mutate(
        candidate,
        rejection_reasons=["WQ_CHECK_FAILED:HIGH_TURNOVER"],
    )
    turnover_exprs = [m.expression for m in turnover_mutations]
    has_smoothing = any(
        "ts_decay_linear" in expr or "ts_mean" in expr for expr in turnover_exprs
    )
    assert has_smoothing

    # 2. Concentrated weight error triggers group ranking
    weight_mutations = agent.mutate(
        candidate,
        rejection_reasons=["WQ_CHECK_FAILED:CONCENTRATED_WEIGHT"],
    )
    weight_exprs = [m.expression for m in weight_mutations]
    assert any("group_rank" in expr or "group_zscore" in expr for expr in weight_exprs)


def test_cited_formula_pattern_is_prioritized_before_llm_variants(monkeypatch):
    settings = Settings(llm_api_key="test-key")
    client = OpenAICompatibleClient(settings)

    monkeypatch.setattr(
        client,
        "complete_json",
        lambda **_: GeneratedAlphaBatch(
            hypothesis="Reversal", expressions=["rank(volume)"]
        ),
    )
    packet = ResearchPacket(
        packet_id="packet-formula",
        source_manifest=["hash"],
        claims=[
            ResearchClaim(
                claim_id="claim",
                text="Official formula",
                source_ids=["source"],
                as_of=datetime.now(timezone.utc),
                leakage_checked=True,
            )
        ],
        hypothesis="Reversal",
        formula_patterns=["-group_rank(close-open, subindustry)"],
        created_at=datetime.now(timezone.utc),
    )

    result = AlphaGenerator(client=client, catalog=default_catalog()).generate(packet)

    assert result.candidates[0].expression == "rank(volume)"
    assert not any("-group_rank" in c.expression for c in result.candidates)
    client.close()


def test_llm_json_parser_accepts_fenced_json():
    assert _parse_json_content('```json\n{"ok": true}\n```') == {"ok": True}


def test_settings_require_automation_and_submission_quota(monkeypatch):
    monkeypatch.setenv("WQB_BROWSER_AUTOMATION_ENABLED", "false")
    monkeypatch.setenv("WQB_DAILY_SUBMISSION_LIMIT", "0")
    monkeypatch.setenv("WQB_SUBMIT_CONTRACT_VERIFIED", "false")
    with pytest.raises(ValueError):
        Settings(_env_file=None, wqb_autonomous_submit_enabled=True, wqb_browser_automation_enabled=False)


def test_httpx_is_available_for_live_compatible_client():
    assert httpx.__version__


def test_llm_client_retries_transient_provider_failure(monkeypatch):
    client = OpenAICompatibleClient(Settings(llm_max_retries=1))
    client._resolved_model_name = "fixture-model"
    responses = iter(
        [
            httpx.Response(503, request=httpx.Request("POST", "http://test")),
            httpx.Response(
                200,
                request=httpx.Request("POST", "http://test"),
                json={
                    "choices": [
                        {
                            "message": {
                                "content": (
                                    '{"hypothesis":"h","expressions":["rank(close)"]}'
                                )
                            }
                        }
                    ],
                    "usage": {"total_tokens": 1},
                },
            ),
        ]
    )
    calls: list[int] = []
    monkeypatch.setattr(
        client._client,
        "post",
        lambda *_args, **_kwargs: calls.append(1) or next(responses),
    )
    monkeypatch.setattr("brain_research.application.llm.time.sleep", lambda _x: None)

    result = client.complete_json(
        system="system",
        user="user",
        response_model=GeneratedAlphaBatch,
    )

    assert result.expressions == ["rank(close)"]
    assert len(calls) == 2
    client.close()


def test_alpha_agent_mutate_expression_targets_low_fitness_and_high_turnover():
    agent = AlphaAgent(
        generator=AlphaGenerator(
            client=OpenAICompatibleClient(Settings(llm_api_key="k")),
            catalog=default_catalog(),
        ),
        catalog=default_catalog(),
    )

    # 1. LOW_FITNESS failure triggers volume & volatility weighting
    fitness_exprs = agent.mutate_expression(
        "rank(close)",
        rejection_reasons=["LOW_FITNESS"],
    )
    assert len(fitness_exprs) > 0
    assert any(
        "group_neutralize" in expr or "group_zscore" in expr or "ts_zscore" in expr or "volume" in expr or "vwap" in expr
        for expr in fitness_exprs
    )

    # 2. HIGH_TURNOVER failure triggers optimal window (d=10, 20) smoothing
    turnover_exprs = agent.mutate_expression(
        "rank(close)",
        rejection_reasons=["HIGH_TURNOVER"],
    )
    assert len(turnover_exprs) > 0
    assert any(
        ("ts_decay_linear" in expr or "ts_mean" in expr)
        and ("10" in expr or "20" in expr)
        for expr in turnover_exprs
    )

    # 3. Combined HIGH_TURNOVER and LOW_FITNESS triggers weighted + smoothed variants
    combined_exprs = agent.mutate_expression(
        "rank(close)",
        rejection_reasons=["HIGH_TURNOVER", "LOW_FITNESS"],
    )
    assert len(combined_exprs) > 0
    assert any(
        ("ts_decay_linear" in expr or "ts_mean" in expr or "ts_decay_exp_window" in expr)
        and ("volume" in expr or "ts_std_dev" in expr)
        for expr in combined_exprs
    )


def test_alpha_agent_mutate_expression_rejects_invalid_expression():
    agent = AlphaAgent(
        generator=AlphaGenerator(
            client=OpenAICompatibleClient(Settings(llm_api_key="k")),
            catalog=default_catalog(),
        ),
        catalog=default_catalog(),
    )

    # 1. Invalid field name is rejected before generating mutations
    invalid_field_exprs = agent.mutate_expression(
        "unknown_field_xyz",
        rejection_reasons=["HIGH_TURNOVER"],
    )
    assert invalid_field_exprs == []

    # 2. Syntax error expression is rejected before generating mutations
    syntax_error_exprs = agent.mutate_expression(
        "rank(close, open)",
        rejection_reasons=["LOW_FITNESS"],
    )
    assert syntax_error_exprs == []

def test_raw_expressions_validated_and_deduped_before_selecting_top_n(monkeypatch):
    settings = Settings(llm_api_key="test-key")
    client = OpenAICompatibleClient(settings)

    invalid_8 = [f"invalid_func_{i}(close)" for i in range(8)]
    valid_8 = [f"ts_decay_linear(rank(close), {i + 1})" for i in range(8)]

    monkeypatch.setattr(
        client,
        "complete_json",
        lambda **_: GeneratedAlphaBatch(
            hypothesis="Test hypothesis",
            expressions=invalid_8 + valid_8,
        ),
    )
    packet = ResearchPacket(
        packet_id="packet-dedupe",
        source_manifest=["hash"],
        claims=[
            ResearchClaim(
                claim_id="claim",
                text="Test claim",
                source_ids=["source"],
                as_of=datetime.now(timezone.utc),
                leakage_checked=True,
            )
        ],
        hypothesis="Test hypothesis",
        created_at=datetime.now(timezone.utc),
    )

    generator = AlphaGenerator(client=client, catalog=default_catalog(), max_candidates=4)
    result = generator.generate(packet)

    assert len(result.candidates) == 4
    assert len(result.rejected_expressions) == 8


def test_fallback_does_not_use_absent_field(monkeypatch):
    from brain_research.domain.alpha import BrainCatalog, CatalogField

    cat = BrainCatalog(
        catalog_version="custom-v1",
        fields=[
            CatalogField(name="close", category="price"),
            CatalogField(name="open", category="price"),
            CatalogField(name="high", category="price"),
            CatalogField(name="low", category="price"),
            CatalogField(name="volume", category="volume"),
            CatalogField(name="vwap", category="price"),
            CatalogField(name="returns", category="price"),
            CatalogField(name="fcf", category="fundamental"),
            CatalogField(name="cap", category="fundamental"),
            CatalogField(name="subindustry", category="group"),
        ],
        operators=default_catalog().operators,
    )

    settings = Settings(llm_api_key="test-key")
    client = OpenAICompatibleClient(settings)

    monkeypatch.setattr(
        client,
        "complete_json",
        lambda **_: GeneratedAlphaBatch(
            hypothesis="Fail",
            expressions=["invalid_expr()"],
        ),
    )
    packet = ResearchPacket(
        packet_id="packet-fb",
        source_manifest=["hash"],
        claims=[
            ResearchClaim(
                claim_id="claim",
                text="Test claim",
                source_ids=["source"],
                as_of=datetime.now(timezone.utc),
                leakage_checked=True,
            )
        ],
        hypothesis="Fail",
        created_at=datetime.now(timezone.utc),
    )

    generator = AlphaGenerator(client=client, catalog=cat, max_candidates=4)
    result = generator.generate(packet)

    assert len(result.candidates) > 0
    compiler = ExpressionCompiler(cat)
    for cand in result.candidates:
        val = compiler.validate(cand.expression)
        assert val.valid
        assert "free_cash_flow" not in val.referenced_fields


def test_negative_sharpe_inversion_round_trips_compiler_valid():
    cat = default_catalog()
    compiler = ExpressionCompiler(cat)
    decision = evaluate_simulation(
        candidate_id="cand-1",
        metrics={"sharpe": -1.8, "fitness": -1.2},
        policy=EvaluationPolicy(
            version="v1",
            min_sharpe=1.0,
            min_fitness=1.0,
            allow_auto_inversion=True,
        ),
        expression="ts_decay_linear(rank(close), 5)",
    )

    assert decision.can_invert
    assert decision.inverted_expression is not None
    val = compiler.validate(decision.inverted_expression)
    assert val.valid, f"Inverted expression invalid: {val.errors}"


def test_semantic_hypothesis_deduplication():
    from brain_research.domain.memory import ResearchMemory
    from brain_research.domain.models import ResearchHypothesis

    mem = ResearchMemory()
    h1 = ResearchHypothesis(
        hypothesis_id="hyp-1",
        statement="Short-term price reversal smoothed by decay window",
    )
    h2 = ResearchHypothesis(
        hypothesis_id="hyp-2",
        statement="short-term price reversal smoothed by decay window!",
    )

    mem.add_hypothesis(h1)
    mem.add_hypothesis(h2)

    assert len(mem.hypotheses) == 1
    assert mem.hypotheses[0].hypothesis_id == "hyp-1"
