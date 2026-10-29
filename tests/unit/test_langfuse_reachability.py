"""Tracing turns itself off when the Langfuse host cannot be reached.

Without this, every span batch export retries against a dead host and floods the run log
(observed after a container restart left the local Langfuse stack down).
"""

from __future__ import annotations

import logging
import socket
from collections.abc import Iterator
from unittest.mock import patch

import pytest

from brain_research.application.tracing_core import LangfuseTracer
from brain_research.config import Settings


def _settings(host: str) -> Settings:
    return Settings(
        langfuse_enabled=True,
        langfuse_public_key="pk-test",
        langfuse_secret_key="sk-test",
        langfuse_host=host,
    )


@pytest.fixture
def listening_port() -> Iterator[int]:
    server = socket.socket()
    server.bind(("127.0.0.1", 0))
    server.listen()
    try:
        yield int(server.getsockname()[1])
    finally:
        server.close()


@pytest.fixture
def closed_port() -> int:
    probe = socket.socket()
    probe.bind(("127.0.0.1", 0))
    port = int(probe.getsockname()[1])
    probe.close()
    return port


@pytest.fixture(autouse=True)
def _fresh_tracer() -> Iterator[None]:
    LangfuseTracer.reset()
    yield
    LangfuseTracer.reset()


def test_unreachable_host_disables_tracing_with_one_warning(
    closed_port: int, caplog: pytest.LogCaptureFixture
) -> None:
    with (
        patch("langfuse.Langfuse") as langfuse,
        caplog.at_level(logging.WARNING),
    ):
        first = LangfuseTracer.get_client(_settings(f"http://127.0.0.1:{closed_port}"))
        second = LangfuseTracer.get_client()

    assert first is None and second is None
    langfuse.assert_not_called()
    warnings = [r for r in caplog.records if "Langfuse" in r.getMessage()]
    assert len(warnings) == 1


def test_reachable_host_creates_the_client(listening_port: int) -> None:
    with patch("langfuse.Langfuse") as langfuse:
        client = LangfuseTracer.get_client(
            _settings(f"http://127.0.0.1:{listening_port}")
        )

    assert client is not None
    langfuse.assert_called_once()
