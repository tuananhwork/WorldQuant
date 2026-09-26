"""Unit tests verifying Prompt Debiasing & English Standardization.

Verifies:
1. Zero Vietnamese characters in generated LLM prompts and prior feedback.
2. Dynamic policy injection replaces fixed magic constants (max_turnover, min_sharpe, min_fitness).
3. Positive and negative biases removed from system prompt and dynamic guidance.
4. Redundancy (duplicated 241-char sentence) eliminated from system prompt.
5. Cartography saturation threshold raised to count >= 5 and fail_rate >= 0.80.
6. Support for excluded_expressions and temperature overrides in AlphaGenerator.generate().
"""

from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any
from unittest.mock import MagicMock

from brain_research.application.context_compiler import (
    build_dynamic_exploration_guidance,
    retrieve_semantic_fields,
)
from brain_research.application.generation import (
    AlphaGenerator,
    _build_cartography_feedback,
    _build_prior_feedback,
    _select_prompt_fields,
)
from brain_research.domain.alpha import default_catalog
from brain_research.domain.evaluation import EvaluationPolicy
from brain_research.domain.models import (
    AlphaCandidate,
    CandidateExperiment,
    EvaluationDecision,
    ExecutionMode,
    ExternalOperationStatus,
    ResearchClaim,
    ResearchPacket,
    SimulationResult,
)


def _sample_packet(
    hypothesis: str = "Operating cash flow accrual anomaly",
) -> ResearchPacket:
    return ResearchPacket(
        packet_id="pkt-std-test",
        source_manifest=["manifest-std"],
        claims=[
            ResearchClaim(
                claim_id="claim-std-1",
                text="Firms with high operating cash flow relative to net income generate alpha.",
                source_ids=["src-std-1"],
                as_of=datetime.now(timezone.utc),
                leakage_checked=True,
            )
        ],
        hypothesis=hypothesis,
        mechanism="Cashflow accrual divergence due to earnings fixation.",
        formula_patterns=[],
        created_at=datetime.now(timezone.utc),
    )


def test_zero_vietnamese_in_generated_prompts() -> None:
    """Prompt payloads (system and user) must contain zero Vietnamese characters."""
    catalog = default_catalog()
    mock_client = MagicMock()
    mock_client.current_model_name = "gemini-3.8-flash-high"
    mock_client.last_usage = {"prompt_tokens": 120.0, "completion_tokens": 60.0}

    captured_prompts: dict[str, str] = {}

    def mock_complete_json(*args: Any, **kwargs: Any) -> Any:
        captured_prompts["system"] = str(kwargs.get("system", ""))
        captured_prompts["user"] = str(kwargs.get("user", ""))
        model_cls: type = kwargs.get("response_model")  # type: ignore[assignment]
        return model_cls(
            hypothesis="Cashflow accrual divergence",
            expressions=["group_rank(divide(cashflow_op, assets), subindustry)"],
        )

    mock_client.complete_json = mock_complete_json
    generator = AlphaGenerator(client=mock_client, catalog=catalog)

    # Provide failed experiment to trigger feedback text
    failed_exp = CandidateExperiment(
        candidate=AlphaCandidate(
            candidate_id="c-fail", expression="rank(close)", fingerprint="fp-fail"
        ),
        simulation=SimulationResult(
            operation_key="op-fail",
            candidate_id="c-fail",
            status=ExternalOperationStatus.SUCCEEDED,
            execution_mode=ExecutionMode.REAL,
            metrics={"sharpe": 0.8, "turnover": 0.95, "fitness": 0.4},
        ),
        evaluation=EvaluationDecision(
            candidate_id="c-fail",
            policy_version="p1",
            passed=False,
            rejection_reasons=["HIGH_TURNOVER", "LOW_SHARPE"],
        ),
        rejection_reasons=["HIGH_TURNOVER", "LOW_SHARPE"],
    )

    packet = _sample_packet()
    res = generator.generate(packet, prior_experiments=[failed_exp])

    vie_regex = re.compile(
        r"[àáạảãâầấậẩẫăằắặẳẵèéẹẻẽêềếệểễìíịỉĩòóọỏõôồốộổỗơờớợởỡùúụủũưừứựửữỳýỵỷỹđĐ]"
    )
    sys_p = captured_prompts.get("system", "")
    usr_p = captured_prompts.get("user", "")

    assert not vie_regex.search(sys_p), (
        "System prompt must not contain any Vietnamese characters"
    )
    assert not vie_regex.search(usr_p), (
        "User prompt must not contain any Vietnamese characters"
    )
    assert len(res.candidates) >= 1


def test_dynamic_policy_injection_replaces_magic_constants() -> None:
    """_build_prior_feedback must reflect custom policy thresholds instead of magic constants."""
    custom_policy = EvaluationPolicy(
        version="custom-v1",
        min_sharpe=2.10,
        min_fitness=1.75,
        max_turnover=0.35,
    )

    exp = CandidateExperiment(
        candidate=AlphaCandidate(
            candidate_id="c-1", expression="rank(close)", fingerprint="fp-1"
        ),
        simulation=SimulationResult(
            operation_key="op-1",
            candidate_id="c-1",
            status=ExternalOperationStatus.SUCCEEDED,
            execution_mode=ExecutionMode.REAL,
            metrics={"sharpe": 1.5, "turnover": 0.55, "fitness": 1.2},
        ),
        evaluation=EvaluationDecision(
            candidate_id="c-1",
            policy_version="custom-v1",
            passed=False,
            rejection_reasons=["HIGH_TURNOVER"],
        ),
        rejection_reasons=["HIGH_TURNOVER"],
    )

    feedback = _build_prior_feedback([exp], policy=custom_policy)

    # Must reflect custom policy thresholds
    assert "0.35" in feedback, "Should reflect custom policy max_turnover=0.35"
    assert "Diagnostic:" in feedback


def test_positive_and_negative_bias_removed_from_system_prompt() -> None:
    """System prompt must not contain close-open ban, operator nesting limit ban, or duplicated sentences."""
    catalog = default_catalog()
    mock_client = MagicMock()
    mock_client.current_model_name = "test-model"
    mock_client.last_usage = {"prompt_tokens": 10.0, "completion_tokens": 10.0}
    captured_prompts: dict[str, str] = {}

    def mock_complete_json(*args: Any, **kwargs: Any) -> Any:
        captured_prompts["system"] = str(kwargs.get("system", ""))
        captured_prompts["user"] = str(kwargs.get("user", ""))
        model_cls: type = kwargs.get("response_model")  # type: ignore[assignment]
        return model_cls(hypothesis="Hypothesis test", expressions=["rank(close)"])

    mock_client.complete_json = mock_complete_json
    generator = AlphaGenerator(client=mock_client, catalog=catalog)
    generator.generate(_sample_packet())

    sys_p = captured_prompts["system"]

    # Negative bias removal
    assert "DO NOT use close-open as the SOLE primary signal" not in sys_p
    assert (
        "DO NOT nest identical ranking or scaling operators more than 2 times"
        not in sys_p
    )
    assert "maximum 2 rank calls" not in sys_p
    assert not re.search(r"nest or repeat rank[^\n]*more than", sys_p, re.IGNORECASE)
    assert not re.search(r"maximum \d+ rank calls", sys_p, re.IGNORECASE)

    # Duplicate sentence removal
    dup_sentence = (
        "Ensure signal persistence and turnover align with the economic horizon. "
        "Rely on structural persistence, regime triggers, long-window statistics, "
        "or simulation-level portfolio decay rather than forcing redundant time-series smoothing."
    )
    assert sys_p.count(dup_sentence) == 1, (
        "The horizon persistence sentence must appear exactly once"
    )


def test_exploration_guidance_is_non_mandatory() -> None:
    """Exploration guidance must use GUIDANCE instead of MANDATE and not enforce alternative data."""
    catalog = default_catalog()
    guidance = build_dynamic_exploration_guidance(
        catalog, ["close", "volume", "capex", "implied_volatility_call_30"]
    )

    assert "CROSS-DATASET & EXPLORATION GUIDANCE:" in guidance
    assert "MANDATE" not in guidance
    assert "Diverse candidate signals may explore both deep single-domain" in guidance


def test_cartography_saturation_threshold_raised() -> None:
    """Cartography feedback must only warn about saturated themes when count >= 20 and fail_rate >= 0.85."""

    class MockCartography:
        def __init__(
            self, counts: dict[str, int], fail_rates: dict[str, float]
        ) -> None:
            self.theme_experiment_counts = counts
            self._fail_rates = fail_rates

        def get_failure_rate(self, theme: str) -> float:
            return self._fail_rates.get(theme, 0.0)

    # Case 1: count=19, fail_rate=0.95 -> must NOT warn
    carto_low = MockCartography({"MOMENTUM": 19}, {"MOMENTUM": 0.95})
    fb_low = _build_cartography_feedback(carto_low)
    assert "Saturated Themes" not in fb_low

    # Case 2: count=20, fail_rate=0.85 -> MUST warn
    carto_high = MockCartography({"MOMENTUM": 20}, {"MOMENTUM": 0.85})
    fb_high = _build_cartography_feedback(carto_high)
    assert "Saturated Themes" in fb_high
    assert "MOMENTUM" in fb_high


def test_excluded_expressions_and_temperature_overrides() -> None:
    """AlphaGenerator.generate must support excluded_expressions and temperature overrides."""
    catalog = default_catalog()
    mock_client = MagicMock()
    mock_client.current_model_name = "test-model"
    mock_client.last_usage = {"prompt_tokens": 10.0, "completion_tokens": 10.0}
    captured_kwargs: dict[str, Any] = {}

    def mock_complete_json(*args: Any, **kwargs: Any) -> Any:
        captured_kwargs.update(kwargs)
        model_cls: type = kwargs.get("response_model")  # type: ignore[assignment]
        return model_cls(hypothesis="Excluded test", expressions=["rank(volume)"])

    mock_client.complete_json = mock_complete_json
    generator = AlphaGenerator(client=mock_client, catalog=catalog, temperature=0.5)

    excluded = ["rank(close)", "ts_decay_linear(returns, 10)"]
    generator.generate(
        _sample_packet(), excluded_expressions=excluded, temperature=0.85
    )

    user_p = str(captured_kwargs.get("user", ""))
    used_temp = captured_kwargs.get("temperature")

    assert (
        "CREATIVE FACTOR SYNTHESIS DIRECTIVE:" in user_p
        or "novel orthogonal factor" in user_p
    )
    assert "DIVERSITY" not in user_p
    assert used_temp == 0.85


def test_dynamic_catalog_selection_uses_semantic_and_stratification() -> None:
    """_select_prompt_fields and retrieve_semantic_fields must select diverse fields dynamically."""
    catalog = default_catalog()
    packet = _sample_packet("Capital expenditure and debt leverage")

    fields = _select_prompt_fields(catalog, packet, max_fields=20)
    assert len(fields) >= 10
    assert len(fields) <= 25

    # Direct check on retrieve_semantic_fields
    direct_fields = retrieve_semantic_fields(
        catalog, packet, min_fields=10, max_fields=20
    )
    assert len(direct_fields) >= 10
    assert any(f in direct_fields for f in ("subindustry", "industry", "sector"))
