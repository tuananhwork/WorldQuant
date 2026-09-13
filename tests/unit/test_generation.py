"""Unit tests verifying formula pattern priming removal, prescriptive directive neutralization,
and dynamic policy threshold usage in generation and reflection flows.
"""

from __future__ import annotations

import inspect
from datetime import datetime, timezone
from typing import Any
from unittest.mock import MagicMock

from brain_research.application.analysis import FindingSynthesizer
from brain_research.application.generation import (
    CORE_PROMPT_FIELDS,
    AlphaGenerator,
    _format_compact_experiment_feedback,
    _legacy_select_prompt_fields,
)
from brain_research.domain.alpha import default_catalog
from brain_research.domain.evaluation import EvaluationPolicy
from brain_research.domain.models import (
    AlphaCandidate,
    CandidateExperiment,
    EvaluationDecision,
    ExecutionMode,
    ExternalOperationStatus,
    FieldIntentBinding,
    FieldIntentMap,
    HypothesisStatus,
    IntentMapStatus,
    MappingKind,
    ResearchClaim,
    ResearchHypothesis,
    ResearchPacket,
    SimulationResult,
)
from brain_research.graph.autonomous import (
    _hypothesis_agent,
    build_evaluation_reflection_feedback,
)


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
            expressions=["group_rank(divide(cashflow_op, assets), subindustry)"],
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
            expressions=["group_rank(volume, subindustry)"],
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
    assert any(
        "subtract(ts_mean(returns,20),returns)" in expression
        and "ts_rank(volume,20)" in expression
        for expression in expressions
    )


def test_price_volume_fallback_respects_historical_exclusions() -> None:
    catalog = default_catalog()
    mock_client = MagicMock()
    mock_client.current_model_name = "gemini-3.8-flash-high"
    mock_client.last_usage = {"prompt_tokens": 100.0, "completion_tokens": 50.0}

    def mock_complete_json(*args: Any, **kwargs: Any) -> Any:
        model_cls: type = kwargs["response_model"]
        return model_cls(
            hypothesis="Price-volume reversion",
            expressions=["group_rank(volume, subindustry)"],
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
            expressions=["group_rank(divide(cashflow_op, assets), subindustry)"],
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
    assert "Consider applying temporal smoothing, regime conditioning, or state persistence to reduce churn." in to_feedback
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
    assert "Diagnostic Analysis: Signal failed CONCENTRATED_WEIGHT limits (low active stock coverage)." in cw_feedback
    assert "The utilized dataset fields may have high sparsity across the target universe." in cw_feedback
    assert "Incorporate group neutralization to balance portfolio exposure" not in cw_feedback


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
            expressions=["group_rank(divide(cashflow_op, assets), sector)"],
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

    generator.generate(packet=_make_packet(), mode="exploitation", parent_candidate=parent_exp)

    user_prompt = captured_prompts.get("user", "")
    assert "- Directed Mutation Directives: Formulate orthogonal structural parameter adjustments, multi-scale smoothing, or outlier demotion while strictly preserving the core economic mechanism without copying exact formula syntax." in user_prompt
    assert "optimize ts_decay_linear lookback" not in user_prompt


def test_core_prompt_fields_deprecated_and_legacy_select_fields() -> None:
    """CORE_PROMPT_FIELDS is deprecated for backward compat, and _legacy_select_prompt_fields works dynamically."""
    assert isinstance(CORE_PROMPT_FIELDS, tuple)
    assert len(CORE_PROMPT_FIELDS) > 0

    catalog = default_catalog()
    packet = _make_packet()
    selected = _legacy_select_prompt_fields(catalog=catalog, packet=packet)
    assert isinstance(selected, list)
    assert len(selected) > 0
    # Must be valid catalog fields
    available = {f.name for f in catalog.fields}
    assert all(f in available for f in selected)


def test_build_evaluation_reflection_feedback_neutralized() -> None:
    """build_evaluation_reflection_feedback provides objective guidance without prescriptive operators."""
    feedback = build_evaluation_reflection_feedback(
        candidate_expr="rank((open - close) / (high - low))",
        metrics={"sharpe": 1.5, "turnover": 0.85, "fitness": 1.1},
        rejection_reasons=["HIGH_TURNOVER"],
    )
    assert "Educational guidance: To reduce excessive turnover, consider temporal smoothing over lookback horizons aligned with signal frequency, or regime-switching state persistence to improve holding persistence. Cross-sectional truncations alone cannot reduce turnover for daily-reversing price signals." in feedback
    assert "ts_mean(x, d)" not in feedback
    assert "ts_decay_linear(x, d)" not in feedback
    assert "trade_when(condition, alpha, exit)" not in feedback


def test_hypothesis_system_prompt_hurdle_language() -> None:
    """Autonomous hypothesis system prompt uses policy-neutral terminology instead of hardcoded numbers."""
    source = inspect.getsource(_hypothesis_agent)
    assert "(e.g. Sharpe below hurdle, Turnover above policy limit)" in source
    assert "(e.g. Sharpe < 1.25, Turnover > 0.70)" not in source


def test_finding_synthesizer_respects_dynamic_policy_thresholds() -> None:
    """FindingSynthesizer uses active evaluation policy thresholds instead of hardcoded 1.25/0.70."""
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
    strict_policy = EvaluationPolicy(version="strict-1", min_sharpe=1.8, max_turnover=0.40)
    strict_synthesizer = FindingSynthesizer(policy=strict_policy)
    finding_strict = strict_synthesizer.synthesize(
        hypothesis=hyp,
        experiments=[exp],
        policy=strict_policy,
    )
    assert finding_strict is not None
    assert exp.experiment_id not in finding_strict.supporting_experiments

    # 2. With permissive policy (min_sharpe=1.2, max_turnover=0.60), experiment IS supporting
    permissive_policy = EvaluationPolicy(version="perm-1", min_sharpe=1.2, max_turnover=0.60)
    permissive_synthesizer = FindingSynthesizer(policy=permissive_policy)
    finding_perm = permissive_synthesizer.synthesize(
        hypothesis=hyp,
        experiments=[exp],
        policy=permissive_policy,
    )
    assert finding_perm is not None
    assert exp.experiment_id in finding_perm.supporting_experiments
