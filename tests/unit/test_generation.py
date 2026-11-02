"""Unit tests verifying formula pattern priming removal, prescriptive directive neutralization,
and dynamic policy threshold usage in generation and reflection flows.
"""

from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock

import pytest

import brain_research.application.generation as generation_module
from brain_research.agents.alpha_agent import AlphaAgent
from brain_research.application.analysis_synthesis import FindingSynthesizer
from brain_research.application.generation import (
    AlphaGenerator,
    CompatibleFieldList,
    GeneratedAlphaBatch,
    GenerationScopeUnsupportedError,
    _format_compact_experiment_feedback,
)
from brain_research.domain.alpha import default_catalog
from brain_research.domain.alpha_default_catalog import (
    BrainCatalog,
    CatalogField,
    CatalogOperator,
)
from brain_research.domain.evaluation_submission import EvaluationPolicy
from brain_research.domain.models import AlphaCandidate, CandidateExperiment
from brain_research.domain.models_core import ExecutionMode, ExternalOperationStatus
from brain_research.domain.models_execution import EvaluationDecision, SimulationResult
from brain_research.domain.models_research import (
    CanonicalHypothesisCard,
    FieldIntentBinding,
    FieldIntentMap,
    HypothesisStatus,
    IntentMapStatus,
    MappingKind,
    ResearchClaim,
    ResearchHypothesis,
    ResearchPacket,
    TransferabilityStatus,
)
from brain_research.graph.nodes.evaluation_nodes_support import (
    build_evaluation_reflection_feedback,
)
from brain_research.llm_contracts.generation.schemas import GeneratedCandidate


def _make_packet(
    hypothesis: str = "Operating cash flow accrual anomaly",
    formula_patterns: list[str] | None = None,
) -> ResearchPacket:
    return ResearchPacket(
        packet_id="pkt-gen-test",
        source_manifest=["src-manifest-1"],
        claims=[
            ResearchClaim(
                claim_id="claim-gen-1",
                text="Operating cash flows provide high quality forward returns signal.",
                source_ids=["src-1"],
                as_of=datetime.now(timezone.utc),
                leakage_checked=True,
            )
        ],
        hypothesis=hypothesis,
        mechanism="Cash flow accrual divergence.",
        formula_patterns=formula_patterns if formula_patterns is not None else [],
        created_at=datetime.now(timezone.utc),
    )


def _topology_rotation_fixture() -> tuple[
    ResearchPacket,
    CanonicalHypothesisCard,
    FieldIntentMap,
    str,
]:
    packet = _make_packet("Analyst cash-flow quality").model_copy(
        update={
            "hypothesis_id": "hyp-topology-rotation",
            "lineage_id": "lineage-topology-rotation",
        }
    )
    card = CanonicalHypothesisCard(
        hypothesis_id="hyp-topology-rotation",
        lineage_id="lineage-topology-rotation",
        statement=packet.hypothesis,
        economic_mechanism="cash-flow quality",
        required_intents=["cashflow_op"],
        transferability_status=TransferabilityStatus.DIRECT,
    )
    intent_map = FieldIntentMap(
        hypothesis_id=card.hypothesis_id,
        card_hash=card.card_hash,
        required_intents=["cashflow_op"],
        covered_intents=["cashflow_op"],
        status=IntentMapStatus.SUPPORTED,
        bindings=[
            FieldIntentBinding(
                intent="cashflow_op",
                selected_fields=["cashflow_op"],
                mapping_kind=MappingKind.DIRECT,
                metadata_authoritative=True,
            )
        ],
    )
    historical = "group_neutralize(ts_decay_linear(group_rank(assets,subindustry),5),subindustry)"
    return packet, card, intent_map, historical


def _run_provider_topology_rotation_case(
    monkeypatch: Any,
    *,
    gate_admitted: set[str],
) -> tuple[Any, dict[str, Any]]:
    packet, card, intent_map, historical = _topology_rotation_fixture()
    provider_expression = "group_neutralize(ts_decay_linear(group_rank(cashflow_op,subindustry),5),subindustry)"
    fallback_calls: dict[str, Any] = {}
    client = MagicMock()
    client.current_model_name = "test-model"
    client.last_usage = {}

    def mock_complete_json(*args: Any, **kwargs: Any) -> Any:
        model_cls: type = kwargs["response_model"]
        return model_cls(
            hypothesis=packet.hypothesis,
            candidates=[
                GeneratedCandidate(expression=provider_expression),
                GeneratedCandidate(expression="rank(close)"),
                GeneratedCandidate(expression="rank(volume)"),
                GeneratedCandidate(expression="rank(returns)"),
            ],
        )

    client.complete_json = mock_complete_json

    class Gate:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            pass

        def check(self, _card: Any, expression: str, **kwargs: Any) -> Any:
            fallback_calls.setdefault("gate", []).append((expression, kwargs))
            return SimpleNamespace(
                passed=expression in gate_admitted,
                reasons=["test semantic rejection"]
                if expression not in gate_admitted
                else [],
                coverage=None,
            )

    monkeypatch.setattr(generation_module, "ExpressionFeasibilityGate", Gate)

    generator = AlphaGenerator(
        client=client, catalog=default_catalog(), max_candidates=4
    )
    result = AlphaAgent(generator=generator, catalog=default_catalog()).generate(
        packet,
        prior_experiments=[
            CandidateExperiment(
                candidate=AlphaCandidate(
                    candidate_id="historical-topology",
                    expression=historical,
                    fingerprint="historical-topology",
                )
            )
        ],
        canonical_hypothesis_card=card,
        field_intent_map=intent_map,
        pipeline_v2_mode="enforced",
    )
    return result, fallback_calls


def test_provider_survivors_repeating_historical_topology_fail_closed(
    monkeypatch: Any,
) -> None:
    provider_expression = "group_neutralize(ts_decay_linear(group_rank(cashflow_op,subindustry),5),subindustry)"
    result, _ = _run_provider_topology_rotation_case(
        monkeypatch,
        gate_admitted={provider_expression},
    )

    assert result.candidates == []
    assert result.rejection_reasons["structural_repeat"] >= 1
    assert result.rejection_reasons["structural_repeat_exhausted"] == 1


def test_novel_provider_survivor_remains_without_fallback(monkeypatch: Any) -> None:
    provider_expression = "group_neutralize(ts_decay_linear(group_rank(cashflow_op,subindustry),5),subindustry)"
    novel_provider_expression = "rank(close)"
    result, fallback_calls = _run_provider_topology_rotation_case(
        monkeypatch,
        gate_admitted={provider_expression, novel_provider_expression},
    )

    assert [candidate.expression for candidate in result.candidates] == [
        novel_provider_expression
    ]
    assert any(
        expression.startswith("group_neutralize(ts_decay_linear(group_rank(")
        for expression, _ in fallback_calls["gate"]
    )


def test_formula_patterns_not_injected_into_user_prompt() -> None:
    """packet.formula_patterns must NOT be injected into user prompt string."""
    catalog = default_catalog()
    mock_client = MagicMock()
    mock_client.current_model_name = "gemini-3.8-flash-high"
    mock_client.last_usage = {"prompt_tokens": 100.0, "completion_tokens": 50.0}

    captured_prompts: dict[str, str] = {}

    def mock_complete_json(*args: Any, **kwargs: Any) -> Any:
        captured_prompts["user"] = str(kwargs.get("user", ""))
        model_cls: type = kwargs.get("response_model")  # type: ignore[assignment]
        return model_cls(
            hypothesis="Accrual divergence",
            candidates=[
                GeneratedCandidate(
                    expression="group_rank(divide(cashflow_op, assets), subindustry)"
                )
            ],
        )

    mock_client.complete_json = mock_complete_json
    generator = AlphaGenerator(client=mock_client, catalog=catalog)

    patterns = ["group_rank(ts_decay_linear(close, 5), subindustry)", "rank(volume)"]
    packet = _make_packet(formula_patterns=patterns)

    generator.generate(packet=packet)

    user_prompt = captured_prompts.get("user", "")
    assert "Formula patterns extracted from cited sources" not in user_prompt
    for pat in patterns:
        assert pat not in user_prompt


def test_price_volume_contract_adds_bounded_reversion_motif() -> None:
    catalog = default_catalog()
    mock_client = MagicMock()
    mock_client.current_model_name = "gemini-3.8-flash-high"
    mock_client.last_usage = {"prompt_tokens": 100.0, "completion_tokens": 50.0}

    def mock_complete_json(*args: Any, **kwargs: Any) -> Any:
        model_cls: type = kwargs["response_model"]
        return model_cls(
            hypothesis="Price-volume reversion",
            candidates=[
                GeneratedCandidate(expression="group_rank(volume, subindustry)")
            ],
        )

    mock_client.complete_json = mock_complete_json
    generator = AlphaGenerator(client=mock_client, catalog=catalog, max_candidates=4)
    packet = _make_packet("Short-horizon price-volume reversion")
    packet = packet.model_copy(
        update={
            "target_categories": ["PRICE_VOLUME"],
            "target_field_keywords": ["volume", "returns"],
        }
    )

    intent_map = FieldIntentMap(
        hypothesis_id="hyp-price-volume",
        card_hash="card-price-volume",
        required_intents=["volume", "returns"],
        covered_intents=["volume", "returns"],
        status=IntentMapStatus.SUPPORTED,
        bindings=[
            FieldIntentBinding(
                intent="volume",
                selected_fields=["volume"],
                mapping_kind=MappingKind.DIRECT,
            ),
            FieldIntentBinding(
                intent="returns",
                selected_fields=["returns"],
                mapping_kind=MappingKind.DIRECT,
            ),
        ],
    )

    result = generator.generate(packet=packet, field_intent_map=intent_map)

    expressions = {candidate.expression for candidate in result.candidates}
    assert (
        "group_rank(volume, subindustry)" in expressions
        or "group_rank(volume,subindustry)" in expressions
    )
    for expr in expressions:
        assert not expr.startswith("group_neutralize(ts_decay_linear(multiply(subtract")


def test_price_volume_fallback_respects_historical_exclusions() -> None:
    catalog = default_catalog()
    mock_client = MagicMock()
    mock_client.current_model_name = "gemini-3.8-flash-high"
    mock_client.last_usage = {"prompt_tokens": 100.0, "completion_tokens": 50.0}

    def mock_complete_json(*args: Any, **kwargs: Any) -> Any:
        model_cls: type = kwargs["response_model"]
        return model_cls(
            hypothesis="Price-volume reversion",
            candidates=[
                GeneratedCandidate(expression="group_rank(volume, subindustry)")
            ],
        )

    mock_client.complete_json = mock_complete_json
    generator = AlphaGenerator(client=mock_client, catalog=catalog, max_candidates=4)
    packet = _make_packet("Short-horizon price-volume reversion").model_copy(
        update={
            "target_categories": ["PRICE_VOLUME"],
            "target_field_keywords": ["volume", "returns"],
        }
    )
    intent_map = FieldIntentMap(
        hypothesis_id="hyp-price-volume",
        card_hash="card-price-volume",
        required_intents=["volume", "returns"],
        covered_intents=["volume", "returns"],
        status=IntentMapStatus.SUPPORTED,
        bindings=[
            FieldIntentBinding(
                intent="volume",
                selected_fields=["volume"],
                mapping_kind=MappingKind.DIRECT,
            ),
            FieldIntentBinding(
                intent="returns",
                selected_fields=["returns"],
                mapping_kind=MappingKind.DIRECT,
            ),
        ],
    )
    historical = (
        "group_neutralize(ts_decay_linear(multiply("
        "subtract(ts_mean(returns,20),returns),ts_rank(volume,20)),10),subindustry)"
    )

    result = generator.generate(
        packet=packet,
        field_intent_map=intent_map,
        excluded_expressions=[historical],
    )

    assert historical not in {candidate.expression for candidate in result.candidates}


def test_generation_separates_field_scope_telemetry_and_filters_out_of_scope_fields(
    monkeypatch: Any,
) -> None:
    """Resolved intent/allocation fields may authorize expressions; raw scope hints may not."""
    catalog = default_catalog()
    mock_client = MagicMock()
    mock_client.current_model_name = "test-model"
    mock_client.last_usage = {}
    captured: dict[str, Any] = {}

    monkeypatch.setattr(
        generation_module,
        "_select_prompt_fields",
        lambda *args, **kwargs: CompatibleFieldList(
            ["volume"],
            compatibility={"catalog_supported": True, "is_supported": True},
        ),
    )

    def mock_complete_json(*args: Any, **kwargs: Any) -> Any:
        captured.update(kwargs["metadata"])
        model_cls: type = kwargs["response_model"]
        return model_cls(
            hypothesis="Scoped field test",
            candidates=[
                GeneratedCandidate(expression="rank(assets)"),
                GeneratedCandidate(expression="rank(returns)"),
                GeneratedCandidate(expression="rank(close)"),
            ],
        )

    mock_client.complete_json = mock_complete_json
    intent_map = FieldIntentMap(
        hypothesis_id="hyp-scope",
        card_hash="a" * 64,
        required_intents=["quality"],
        covered_intents=["quality"],
        status=IntentMapStatus.SUPPORTED,
        bindings=[
            FieldIntentBinding(
                intent="quality",
                selected_fields=["assets"],
                mapping_kind=MappingKind.DIRECT,
            )
        ],
    )

    result = AlphaGenerator(
        client=mock_client, catalog=catalog, max_candidates=4
    ).generate(
        _make_packet(),
        field_intent_map=intent_map,
        allocation_contract={"candidate_fields": ["returns", "unresolved_signal"]},
    )

    expressions = {candidate.expression for candidate in result.candidates}
    assert result.selected_prompt_fields == ["volume"]
    assert result.required_intent_fields == ["assets"]
    assert result.allocation_candidate_fields == ["returns"]
    assert result.unresolved_allocation_fields == ["unresolved_signal"]
    assert result.authoritative_scope_fields == ["assets", "returns"]
    assert "rank(assets)" in expressions
    assert "rank(returns)" in expressions
    assert "rank(close)" not in expressions
    assert captured["selected_prompt_fields"] == ["volume"]
    assert captured["required_intent_fields"] == ["assets"]
    assert captured["allocation_candidate_fields"] == ["returns"]
    assert captured["unresolved_allocation_fields"] == ["unresolved_signal"]
    assert captured["authoritative_scope_fields"] == ["assets", "returns"]
    assert captured["allocation_contract"]["candidate_fields"] == ["returns"]


def test_supported_event_only_intent_map_fails_before_provider_call() -> None:
    catalog = BrainCatalog(
        catalog_version="event-only-generation-v1",
        fields=[
            CatalogField(
                name="event_signal",
                category="NEWS_SENTIMENT",
                data_type="matrix",
                is_event=True,
                region="USA",
                universe="TOP3000",
                delay=1,
                coverage=1.0,
            )
        ],
        operators=[CatalogOperator(name="rank", min_args=1, max_args=1)],
    )
    mock_client = MagicMock()
    mock_client.current_model_name = "test-model"
    mock_client.last_usage = {}
    intent_map = FieldIntentMap(
        hypothesis_id="hyp-event-only",
        card_hash="e" * 64,
        required_intents=["event_signal"],
        covered_intents=["event_signal"],
        status=IntentMapStatus.SUPPORTED,
        bindings=[
            FieldIntentBinding(
                intent="event_signal",
                selected_fields=["event_signal"],
                mapping_kind=MappingKind.DIRECT,
                is_event=True,
            )
        ],
    )

    with pytest.raises(GenerationScopeUnsupportedError) as exc_info:
        AlphaGenerator(client=mock_client, catalog=catalog).generate(
            _make_packet(),
            field_intent_map=intent_map,
        )

    assert "event_signal" in str(exc_info.value)
    assert exc_info.value.incompatible_required_intent_fields == ["event_signal"]
    assert "regular" in str(exc_info.value).lower()
    mock_client.complete_json.assert_not_called()


def test_supported_mixed_intent_map_fails_before_provider_call() -> None:
    catalog = BrainCatalog(
        catalog_version="mixed-event-generation-v1",
        fields=[
            CatalogField(
                name="regular_signal", category="FUNDAMENTAL", data_type="matrix"
            ),
            CatalogField(
                name="event_signal",
                category="NEWS_SENTIMENT",
                data_type="matrix",
                is_event=True,
            ),
        ],
        operators=[CatalogOperator(name="rank", min_args=1, max_args=1)],
    )
    mock_client = MagicMock()
    mock_client.current_model_name = "test-model"
    mock_client.last_usage = {}
    intent_map = FieldIntentMap(
        hypothesis_id="hyp-mixed-event",
        card_hash="f" * 64,
        required_intents=["regular_signal", "event_signal"],
        covered_intents=["regular_signal", "event_signal"],
        status=IntentMapStatus.SUPPORTED,
        bindings=[
            FieldIntentBinding(
                intent="regular_signal",
                selected_fields=["regular_signal"],
                mapping_kind=MappingKind.DIRECT,
            ),
            FieldIntentBinding(
                intent="event_signal",
                selected_fields=["event_signal"],
                mapping_kind=MappingKind.DIRECT,
                is_event=True,
            ),
        ],
    )

    with pytest.raises(GenerationScopeUnsupportedError) as exc_info:
        AlphaGenerator(client=mock_client, catalog=catalog).generate(
            _make_packet(),
            field_intent_map=intent_map,
        )

    assert exc_info.value.incompatible_required_intent_fields == ["event_signal"]
    assert "event_signal" in str(exc_info.value)
    mock_client.complete_json.assert_not_called()


def test_event_allocation_field_is_unresolved_with_diagnostic() -> None:
    catalog = BrainCatalog(
        catalog_version="event-allocation-generation-v1",
        fields=[
            CatalogField(
                name="regular_signal",
                category="FUNDAMENTAL",
                data_type="matrix",
                region="USA",
                universe="TOP3000",
                delay=1,
                coverage=1.0,
            ),
            CatalogField(
                name="event_signal",
                category="NEWS_SENTIMENT",
                data_type="matrix",
                is_event=True,
                region="USA",
                universe="TOP3000",
                delay=1,
                coverage=1.0,
            ),
        ],
        operators=[CatalogOperator(name="rank", min_args=1, max_args=1)],
    )
    mock_client = MagicMock()
    mock_client.current_model_name = "test-model"
    mock_client.last_usage = {}
    mock_client.complete_json.return_value = GeneratedAlphaBatch(
        hypothesis="Regular signal",
        candidates=[GeneratedCandidate(expression="rank(regular_signal)")],
    )

    result = AlphaGenerator(client=mock_client, catalog=catalog).generate(
        _make_packet(),
        allocation_contract={"candidate_fields": ["event_signal"]},
    )

    assert result.allocation_candidate_fields == []
    assert result.unresolved_allocation_fields == ["event_signal"]
    assert result.allocation_diagnostics == [
        {"field": "event_signal", "reason": "event_field_excluded"}
    ]


def test_unresolved_allocation_field_is_not_rendered_as_a_prompt_field(
    monkeypatch: Any,
) -> None:
    """An unresolved allocation name is telemetry only and cannot enter the prompt contract."""
    catalog = default_catalog()
    mock_client = MagicMock()
    mock_client.current_model_name = "test-model"
    mock_client.last_usage = {}
    captured: dict[str, str] = {}
    monkeypatch.setattr(
        generation_module,
        "_select_prompt_fields",
        lambda *args, **kwargs: CompatibleFieldList(
            ["volume"],
            compatibility={"catalog_supported": True, "is_supported": True},
        ),
    )

    def mock_complete_json(*args: Any, **kwargs: Any) -> Any:
        captured.setdefault("user", kwargs["user"])
        model_cls: type = kwargs["response_model"]
        return model_cls(
            hypothesis="Unresolved allocation test",
            candidates=[GeneratedCandidate(expression="rank(unresolved_signal)")],
        )

    mock_client.complete_json = mock_complete_json
    result = AlphaGenerator(client=mock_client, catalog=catalog).generate(
        _make_packet(),
        allocation_contract={"candidate_fields": ["unresolved_signal"]},
    )

    assert result.allocation_candidate_fields == []
    assert result.unresolved_allocation_fields == ["unresolved_signal"]
    assert "unresolved_signal" not in captured["user"]
    assert all(
        "unresolved_signal" not in candidate.expression
        for candidate in result.candidates
    )


def test_formula_patterns_bypass_and_score_bonus_removed() -> None:
    """Formula patterns must NOT bypass LLM generation or receive an artificial score bonus."""
    catalog = default_catalog()
    mock_client = MagicMock()
    mock_client.current_model_name = "gemini-3.8-flash-high"
    mock_client.last_usage = {"prompt_tokens": 100.0, "completion_tokens": 50.0}

    def mock_complete_json(*args: Any, **kwargs: Any) -> Any:
        model_cls: type = kwargs.get("response_model")  # type: ignore[assignment]
        return model_cls(
            hypothesis="Accrual divergence",
            candidates=[
                GeneratedCandidate(
                    expression="group_rank(divide(cashflow_op, assets), subindustry)"
                )
            ],
        )

    mock_client.complete_json = mock_complete_json
    generator = AlphaGenerator(client=mock_client, catalog=catalog)

    # Supply an explicit formula pattern that LLM did NOT generate
    unwanted_pattern = "rank(ts_mean(close, 20))"
    packet = _make_packet(formula_patterns=[unwanted_pattern])

    batch = generator.generate(packet=packet)

    # The unwanted pattern must NOT be in candidates because LLM didn't produce it
    candidate_exprs = [c.expression for c in batch.candidates]
    assert not any("ts_mean" in expr for expr in candidate_exprs)
    assert any("group_rank" in expr for expr in candidate_exprs)


def test_remediation_directives_neutralized_in_compact_feedback() -> None:
    """Ensure _format_compact_experiment_feedback uses neutral, non-prescriptive directives."""
    # 1. High turnover feedback
    to_feedback = _format_compact_experiment_feedback(
        expr="rank(open - close)",
        sharpe=1.4,
        turnover=0.85,
        fitness=1.2,
        reasons=["HIGH_TURNOVER"],
        sim_status="SUCCEEDED",
        error_code=None,
        max_turnover=0.70,
        min_turnover=0.01,
        min_sharpe=1.25,
        min_fitness=1.0,
    )
    assert "Turnover exceeded policy limit (0.70)" in to_feedback
    assert "smoothing" not in to_feedback.lower()
    assert "Apply ts_decay_linear or group_rank to reduce churn" not in to_feedback

    # 2. Concentrated weight feedback
    cw_feedback = _format_compact_experiment_feedback(
        expr="rank(open - close)",
        sharpe=1.4,
        turnover=0.35,
        fitness=1.2,
        reasons=["CONCENTRATED_WEIGHT"],
        sim_status="SUCCEEDED",
        error_code=None,
        max_turnover=0.70,
        min_turnover=0.01,
        min_sharpe=1.25,
        min_fitness=1.0,
    )
    assert "Diagnostic: Signal failed CONCENTRATED_WEIGHT limits." in cw_feedback
    assert "Field sparsity is unverified" in cw_feedback
    assert (
        "Incorporate group neutralization to balance portfolio exposure"
        not in cw_feedback
    )


def test_band2_mutation_directives_neutralized() -> None:
    """Ensure Band 2 exploitation telemetry uses neutral directives without prescriptive operator recipes."""
    catalog = default_catalog()
    mock_client = MagicMock()
    mock_client.current_model_name = "gemini-3.8-flash-high"
    mock_client.last_usage = {"prompt_tokens": 100.0, "completion_tokens": 50.0}

    captured_prompts: dict[str, str] = {}

    def mock_complete_json(*args: Any, **kwargs: Any) -> Any:
        captured_prompts["user"] = str(kwargs.get("user", ""))
        model_cls: type = kwargs.get("response_model")  # type: ignore[assignment]
        return model_cls(
            hypothesis="Mutated hypothesis",
            candidates=[
                GeneratedCandidate(
                    expression="group_rank(divide(cashflow_op, assets), sector)"
                )
            ],
        )

    mock_client.complete_json = mock_complete_json
    generator = AlphaGenerator(client=mock_client, catalog=catalog)

    parent_exp = CandidateExperiment(
        candidate=AlphaCandidate(
            candidate_id="c-parent-1",
            expression="group_rank(divide(cashflow_op, assets), subindustry)",
            fingerprint="fp-parent-1",
        ),
        simulation=SimulationResult(
            operation_key="op-p1",
            candidate_id="c-parent-1",
            status=ExternalOperationStatus.SUCCEEDED,
            execution_mode=ExecutionMode.REAL,
            metrics={"sharpe": 1.6, "turnover": 0.85, "fitness": 1.3},
        ),
        evaluation=EvaluationDecision(
            candidate_id="c-parent-1",
            policy_version="v1",
            passed=False,
            rejection_reasons=["HIGH_TURNOVER"],
        ),
        rejection_reasons=["HIGH_TURNOVER"],
    )

    generator.generate(
        packet=_make_packet(), mode="exploitation", parent_candidate=parent_exp
    )

    user_prompt = captured_prompts.get("user", "")
    assert "Mutation Constraint" in user_prompt
    assert "preserve the core economic mechanism" in user_prompt
    assert "Directed Mutation Directives" not in user_prompt
    assert "outlier demotion" not in user_prompt
    assert "optimize ts_decay_linear lookback" not in user_prompt


def test_build_evaluation_reflection_feedback_neutralized() -> None:
    """build_evaluation_reflection_feedback provides objective guidance without prescriptive operators."""
    feedback = build_evaluation_reflection_feedback(
        candidate_expr="rank((open - close) / (high - low))",
        metrics={"sharpe": 1.5, "turnover": 0.85, "fitness": 1.1},
        rejection_reasons=["HIGH_TURNOVER"],
    )
    assert "HIGH_TURNOVER" in feedback
    assert "ts_mean(x, d)" not in feedback
    assert "ts_decay_linear(x, d)" not in feedback
    assert "trade_when(condition, alpha, exit)" not in feedback


def test_hypothesis_system_prompt_hurdle_language() -> None:
    """Autonomous hypothesis system prompt uses policy-neutral terminology instead of hardcoded numbers."""
    from brain_research.llm_contracts.hypothesis.prompts import (
        build_planner_system_prompt,
    )

    for pivot in (True, False):
        prompt = build_planner_system_prompt(
            pivot=pivot,
            universe="TOP3000",
            region="USA",
            catalog_categories=["FUNDAMENTAL"],
            catalog_intents=["total_assets"],
        )
        assert "active policy thresholds" in prompt
        assert "1.25" not in prompt and "0.70" not in prompt


def test_finding_synthesizer_does_not_requalify_failed_evaluation_with_new_thresholds() -> (
    None
):
    """A policy change cannot qualify an experiment without reevaluation."""
    hyp = ResearchHypothesis(
        hypothesis_id="hyp-dynamic-1",
        statement="Testing dynamic hurdles for accrual anomaly",
        status=HypothesisStatus.ACTIVE,
    )

    # Experiment with Sharpe 1.4, Turnover 0.50 (would pass under default 1.25/0.70)
    exp = CandidateExperiment(
        candidate=AlphaCandidate(
            candidate_id="c-dyn-1",
            expression="group_rank(cashflow_op, subindustry)",
            fingerprint="fp-dyn-1",
        ),
        simulation=SimulationResult(
            operation_key="op-dyn-1",
            candidate_id="c-dyn-1",
            status=ExternalOperationStatus.SUCCEEDED,
            execution_mode=ExecutionMode.REAL,
            metrics={"sharpe": 1.4, "turnover": 0.50, "fitness": 1.1},
        ),
        evaluation=EvaluationDecision(
            candidate_id="c-dyn-1",
            policy_version="v-strict",
            passed=False,
            rejection_reasons=["LOW_SHARPE"],
        ),
        rejection_reasons=["LOW_SHARPE"],
        hypothesis_id="hyp-dynamic-1",
        metrics={"sharpe": 1.4, "turnover": 0.50, "fitness": 1.1},
    )

    # 1. With strict policy (min_sharpe=1.8, max_turnover=0.40), experiment must NOT be supporting
    strict_policy = EvaluationPolicy(
        version="strict-1", min_sharpe=1.8, max_turnover=0.40
    )
    strict_synthesizer = FindingSynthesizer(policy=strict_policy)
    finding_strict = strict_synthesizer.synthesize(
        hypothesis=hyp,
        experiments=[exp],
        policy=strict_policy,
    )
    assert finding_strict is not None
    assert exp.experiment_id not in finding_strict.supporting_experiments

    # A permissive policy is not a replacement for a recorded passing evaluation.
    permissive_policy = EvaluationPolicy(
        version="perm-1", min_sharpe=1.2, max_turnover=0.60
    )
    permissive_synthesizer = FindingSynthesizer(policy=permissive_policy)
    finding_perm = permissive_synthesizer.synthesize(
        hypothesis=hyp,
        experiments=[exp],
        policy=permissive_policy,
    )
    assert finding_perm is not None
    assert exp.experiment_id not in finding_perm.supporting_experiments


def test_generation_block_diagnostics_classify_rejections_and_bound_telemetry(
    monkeypatch: Any,
) -> None:
    catalog = default_catalog()
    mock_client = MagicMock()
    mock_client.current_model_name = "test-model"
    mock_client.last_usage = {}

    monkeypatch.setattr(
        generation_module,
        "_select_prompt_fields",
        lambda *args, **kwargs: CompatibleFieldList(
            ["volume"],
            compatibility={"catalog_supported": True, "is_supported": True},
        ),
    )

    def mock_complete_json(*args: Any, **kwargs: Any) -> Any:
        model_cls: type = kwargs["response_model"]
        return model_cls(
            hypothesis="Diagnostic block",
            candidates=[
                GeneratedCandidate(expression="unknown_operator(close)"),
                GeneratedCandidate(expression="rank(returns)"),
                GeneratedCandidate(expression="rank(rank(rank(volume)))"),
                GeneratedCandidate(expression="rank(rank(rank(volume)))"),
            ],
        )

    mock_client.complete_json = mock_complete_json
    result = AlphaGenerator(client=mock_client, catalog=catalog).generate(
        _make_packet().model_copy(
            update={
                "target_categories": ["PRICE_VOLUME"],
                "target_field_keywords": ["volume"],
            }
        ),
        excluded_expressions=["rank(volume)"],
    )

    assert result.candidates == []
    assert result.rejection_reasons["invalid_syntax"] == 1
    assert result.rejection_reasons["out_of_context"] == 1
    assert result.rejection_reasons["hygiene"] == 1
    assert result.rejection_reasons["duplicate_raw"] == 1
    assert result.historical_exclusion_count == 1
    assert len(result.rejection_diagnostics) <= 8
    assert all("reason" in item for item in result.rejection_diagnostics)
