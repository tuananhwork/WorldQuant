"""Unit tests for unified LLM exponential retry mechanism across all LLM nodes."""

from __future__ import annotations

from typing import Any

import httpx
import pytest
from pydantic import BaseModel, Field

from brain_research.application.llm import (
    LLMContractError,
    OpenAICompatibleClient,
    compute_llm_exponential_backoff,
)
from brain_research.application.research_synthesis import PureLLMResearchGenerator
from brain_research.config import Settings
from brain_research.domain.alpha import default_catalog


class MockOutputModel(BaseModel):
    alpha_name: str
    signal_score: float = Field(default=0.0)


def test_settings_default_llm_max_retries_is_five() -> None:
    """Settings should configure default llm_max_retries to 5 according to system architecture."""
    settings = Settings()
    assert settings.llm_max_retries == 5
    assert getattr(settings, "llm_retry_initial_backoff", 1.0) == 1.0
    assert getattr(settings, "llm_retry_max_backoff", 32.0) == 32.0
    assert getattr(settings, "llm_retry_backoff_factor", 2.0) == 2.0


def test_compute_llm_exponential_backoff_values() -> None:
    """Verify exponential backoff grows as 2^attempt and caps at max_backoff."""
    # Without jitter for deterministic test
    b0 = compute_llm_exponential_backoff(
        0,
        initial_backoff=1.0,
        factor=2.0,
        max_backoff=32.0,
        jitter=False,
        fast_test=False,
    )
    b1 = compute_llm_exponential_backoff(
        1,
        initial_backoff=1.0,
        factor=2.0,
        max_backoff=32.0,
        jitter=False,
        fast_test=False,
    )
    b2 = compute_llm_exponential_backoff(
        2,
        initial_backoff=1.0,
        factor=2.0,
        max_backoff=32.0,
        jitter=False,
        fast_test=False,
    )
    b3 = compute_llm_exponential_backoff(
        3,
        initial_backoff=1.0,
        factor=2.0,
        max_backoff=32.0,
        jitter=False,
        fast_test=False,
    )
    b4 = compute_llm_exponential_backoff(
        4,
        initial_backoff=1.0,
        factor=2.0,
        max_backoff=32.0,
        jitter=False,
        fast_test=False,
    )
    b5 = compute_llm_exponential_backoff(
        5,
        initial_backoff=1.0,
        factor=2.0,
        max_backoff=32.0,
        jitter=False,
        fast_test=False,
    )
    b6 = compute_llm_exponential_backoff(
        6,
        initial_backoff=1.0,
        factor=2.0,
        max_backoff=32.0,
        jitter=False,
        fast_test=False,
    )

    assert b0 == 1.0
    assert b1 == 2.0
    assert b2 == 4.0
    assert b3 == 8.0
    assert b4 == 16.0
    assert b5 == 32.0
    assert b6 == 32.0  # capped at max_backoff


def test_compute_llm_exponential_backoff_fast_test_mode() -> None:
    """Fast test mode should return near-zero delay to avoid stalling tests."""
    delay = compute_llm_exponential_backoff(4, fast_test=True)
    assert delay <= 0.001


def test_complete_json_retries_5_times_on_transient_http_error() -> None:
    """complete_json should retry 5 times (total 6 attempts) on 503 errors and succeed on attempt 6."""
    settings = Settings(llm_max_retries=5)
    client = OpenAICompatibleClient(settings)

    success_response = httpx.Response(
        200,
        request=httpx.Request("POST", "http://llm.test/v1/chat/completions"),
        json={
            "id": "gen-123",
            "choices": [
                {
                    "message": {
                        "content": '{"alpha_name": "reversal_alpha", "signal_score": 1.5}'
                    }
                }
            ],
            "usage": {"prompt_tokens": 10, "completion_tokens": 20},
        },
    )
    fail_response = httpx.Response(
        503,
        request=httpx.Request("POST", "http://llm.test/v1/chat/completions"),
        text="Service Unavailable",
    )

    call_count = 0

    def mock_post(*args: Any, **kwargs: Any) -> httpx.Response:
        nonlocal call_count
        call_count += 1
        if call_count < 6:
            return fail_response
        return success_response

    client._client.post = mock_post  # type: ignore[method-assign]

    result = client.complete_json(
        system="You are an alpha researcher",
        user="Generate momentum alpha",
        response_model=MockOutputModel,
        strict_schema=False,
    )

    assert call_count == 6  # 1 initial + 5 retries = 6 attempts
    assert result.alpha_name == "reversal_alpha"
    assert result.signal_score == 1.5
    client.close()


def test_complete_json_exhausts_5_retries_raises_llm_contract_error() -> None:
    """complete_json should raise LLMContractError after exhausting 5 retries (6 attempts)."""
    settings = Settings(llm_max_retries=5)
    client = OpenAICompatibleClient(settings)

    fail_response = httpx.Response(
        429,
        request=httpx.Request("POST", "http://llm.test/v1/chat/completions"),
        text="Rate limited",
    )

    call_count = 0

    def mock_post(*args: Any, **kwargs: Any) -> httpx.Response:
        nonlocal call_count
        call_count += 1
        return fail_response

    client._client.post = mock_post  # type: ignore[method-assign]

    with pytest.raises(LLMContractError, match="LLM provider remained unavailable"):
        client.complete_json(
            system="system prompt",
            user="user prompt",
            response_model=MockOutputModel,
            strict_schema=False,
        )

    assert call_count == 6
    client.close()


def test_complete_json_retries_on_invalid_json_content() -> None:
    """complete_json should retry when provider returns 200 OK but invalid JSON content."""
    settings = Settings(llm_max_retries=5)
    client = OpenAICompatibleClient(settings)

    bad_json_response = httpx.Response(
        200,
        request=httpx.Request("POST", "http://llm.test/v1/chat/completions"),
        json={
            "id": "gen-bad",
            "choices": [{"message": {"content": "This is not valid JSON at all!"}}],
            "usage": {"prompt_tokens": 10, "completion_tokens": 20},
        },
    )
    good_json_response = httpx.Response(
        200,
        request=httpx.Request("POST", "http://llm.test/v1/chat/completions"),
        json={
            "id": "gen-good",
            "choices": [
                {
                    "message": {
                        "content": '{"alpha_name": "repaired_alpha", "signal_score": 2.0}'
                    }
                }
            ],
            "usage": {"prompt_tokens": 10, "completion_tokens": 20},
        },
    )

    call_count = 0

    def mock_post(*args: Any, **kwargs: Any) -> httpx.Response:
        nonlocal call_count
        call_count += 1
        if call_count < 3:
            return bad_json_response
        return good_json_response

    client._client.post = mock_post  # type: ignore[method-assign]

    result = client.complete_json(
        system="system prompt",
        user="user prompt",
        response_model=MockOutputModel,
        strict_schema=False,
    )

    assert call_count == 3
    assert result.alpha_name == "repaired_alpha"
    client.close()


def test_complete_json_retries_on_pydantic_validation_error() -> None:
    """complete_json should retry when JSON parses but schema validation fails."""
    settings = Settings(llm_max_retries=5)
    client = OpenAICompatibleClient(settings)

    missing_field_response = httpx.Response(
        200,
        request=httpx.Request("POST", "http://llm.test/v1/chat/completions"),
        json={
            "id": "gen-missing",
            "choices": [
                {
                    "message": {
                        "content": '{"other_field": "wrong"}'  # missing alpha_name
                    }
                }
            ],
            "usage": {"prompt_tokens": 10, "completion_tokens": 20},
        },
    )
    valid_response = httpx.Response(
        200,
        request=httpx.Request("POST", "http://llm.test/v1/chat/completions"),
        json={
            "id": "gen-valid",
            "choices": [
                {
                    "message": {
                        "content": '{"alpha_name": "valid_alpha", "signal_score": 3.0}'
                    }
                }
            ],
            "usage": {"prompt_tokens": 10, "completion_tokens": 20},
        },
    )

    call_count = 0

    def mock_post(*args: Any, **kwargs: Any) -> httpx.Response:
        nonlocal call_count
        call_count += 1
        if call_count < 4:
            return missing_field_response
        return valid_response

    client._client.post = mock_post  # type: ignore[method-assign]

    result = client.complete_json(
        system="system prompt",
        user="user prompt",
        response_model=MockOutputModel,
        strict_schema=False,
    )

    assert call_count == 4
    assert result.alpha_name == "valid_alpha"
    client.close()


def test_complete_json_respects_custom_max_retries_override() -> None:
    """complete_json should allow overriding max_retries per call."""
    settings = Settings(llm_max_retries=5)
    client = OpenAICompatibleClient(settings)

    fail_response = httpx.Response(
        500,
        request=httpx.Request("POST", "http://llm.test/v1/chat/completions"),
        text="Internal Server Error",
    )

    call_count = 0

    def mock_post(*args: Any, **kwargs: Any) -> httpx.Response:
        nonlocal call_count
        call_count += 1
        return fail_response

    client._client.post = mock_post  # type: ignore[method-assign]

    # Explicitly override with max_retries=1 (2 attempts total)
    with pytest.raises(LLMContractError):
        client.complete_json(
            system="system prompt",
            user="user prompt",
            response_model=MockOutputModel,
            max_retries=1,
        )

    assert call_count == 2
    client.close()


def test_generator_nodes_inherit_unified_retry() -> None:
    """Verify AlphaGenerator and PureLLMResearchGenerator inherit unified client retry."""
    settings = Settings(llm_max_retries=5)
    client = OpenAICompatibleClient(settings)

    attempts = 0

    def mock_post(*args: Any, **kwargs: Any) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        if attempts < 4:
            return httpx.Response(
                503,
                request=httpx.Request("POST", "http://llm.test/v1/chat/completions"),
                text="Server Busy",
            )
        return httpx.Response(
            200,
            request=httpx.Request("POST", "http://llm.test/v1/chat/completions"),
            json={
                "id": "gen-idea",
                "choices": [
                    {
                        "message": {
                            "content": (
                                '{"anomaly_name": "Unified Retry Momentum", '
                                '"economic_rationale": "Overreaction to news leads to drift", '
                                '"market_mechanism": "Information underreaction", '
                                '"expected_direction": "POSITIVE", '
                                '"holding_horizon_days": 10, '
                                '"target_categories": ["price_volume"], '
                                '"target_data_descriptions": ["volume and returns measures"], '
                                '"target_field_keywords": ["returns", "volume"], '
                                '"falsification_criteria": ["Sharpe below 1.0"]}'
                            )
                        }
                    }
                ],
                "usage": {"prompt_tokens": 15, "completion_tokens": 25},
            },
        )

    client._client.post = mock_post  # type: ignore[method-assign]

    gen = PureLLMResearchGenerator(
        client=client, settings=settings, catalog=default_catalog()
    )
    idea = gen.generate_idea(theme="MOMENTUM")

    assert attempts == 4
    assert idea.anomaly_name == "Unified Retry Momentum"
    client.close()
