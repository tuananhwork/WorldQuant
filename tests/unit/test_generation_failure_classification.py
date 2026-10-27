import pytest

from brain_research.graph.nodes.generation_failure import (
    is_auth_required,
    is_infrastructure_error,
    is_rate_limited,
)


@pytest.mark.parametrize(
    "message",
    [
        "LLM provider request failed (HTTP 429: too many requests)",
        "Rate limit exceeded",
        "rate_limited by provider",
    ],
)
def test_rate_limit_messages_are_detected(message: str) -> None:
    assert is_rate_limited(message)


@pytest.mark.parametrize(
    "message",
    [
        "LLM generated an invalid contract",
        "structured generation did not complete: separate fields rejected",
        "LLM provider request failed (ReadTimeout: time out)",
    ],
)
def test_unrelated_messages_are_not_rate_limited(message: str) -> None:
    assert not is_rate_limited(message)


@pytest.mark.parametrize(
    "message",
    [
        "LLM provider request failed (ReadTimeout: time out)",
        "HTTP 503 service unavailable",
        "connection reset by peer",
    ],
)
def test_transport_failures_are_infrastructure(message: str) -> None:
    assert is_infrastructure_error(message)


def test_schema_failures_are_not_infrastructure_and_auth_is_distinct() -> None:
    assert not is_infrastructure_error("final_selected_fields must have 1 item")
    assert not is_infrastructure_error("invoice 1302 days overdue")
    assert is_auth_required("AUTH_REQUIRED: login")
