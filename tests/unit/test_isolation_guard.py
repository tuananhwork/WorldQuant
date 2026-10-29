"""Unit tests for Telemetry & Database Isolation Guard (Decision 47)."""

from __future__ import annotations

import os
import socket
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from brain_research.application.tracing_core import LangfuseTracer
from brain_research.config import Settings
from brain_research.persistence.runtime_support import create_runtime_engine


def test_isolate_test_telemetry_fixture_active() -> None:
    """Telemetry fixture should disable Langfuse and clear keys."""
    assert os.environ.get("LANGFUSE_ENABLED") == "false"
    assert "LANGFUSE_PUBLIC_KEY" not in os.environ
    assert "LANGFUSE_SECRET_KEY" not in os.environ
    assert LangfuseTracer._client is None


def test_isolate_test_database_fixture_active() -> None:
    """Database fixture should point DATABASE_URL to in-memory SQLite."""
    assert os.environ.get("DATABASE_URL") == "sqlite:///:memory:"
    settings = Settings()
    assert settings.database_url == "sqlite:///:memory:"


def test_safety_guard_blocks_production_database_in_pytest() -> None:
    """Safety guard must block connecting to data/brain-research.db during pytest."""
    settings = Settings(database_url="sqlite:///./data/brain-research.db")
    with pytest.raises(
        RuntimeError,
        match="Safety Guard: Pytest is attempting to connect to production/local database",
    ):
        create_runtime_engine(settings)


def test_safety_guard_allows_with_override_flag(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Safety guard allows brain-research.db if ALLOW_PROD_DB_IN_TEST=true."""
    monkeypatch.setenv("ALLOW_PROD_DB_IN_TEST", "true")
    # Point to a temporary db with the name brain-research.db to avoid touching real db
    test_db = tmp_path / "brain-research.db"
    settings = Settings(database_url=f"sqlite:///{test_db}")
    engine = create_runtime_engine(settings)
    assert engine is not None
    engine.dispose()


def test_safety_guard_allows_memory_and_temp_dbs() -> None:
    """Safety guard allows in-memory and non-brain-research.db SQLite URLs."""
    settings = Settings(database_url="sqlite:///:memory:")
    engine = create_runtime_engine(settings)
    assert engine is not None
    engine.dispose()


def test_langfuse_client_receives_environment(
    monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest
) -> None:
    """LangfuseTracer.get_client should pass environment to Langfuse client."""
    LangfuseTracer.reset()
    server = socket.socket()
    server.bind(("127.0.0.1", 0))
    server.listen()
    request.addfinalizer(server.close)
    settings = Settings(
        langfuse_enabled=True,
        langfuse_public_key="pk-test",
        langfuse_secret_key="sk-test",
        langfuse_host=f"http://127.0.0.1:{server.getsockname()[1]}",
        environment="staging",
    )
    with patch("langfuse.Langfuse") as mock_langfuse:
        client = LangfuseTracer.get_client(settings)
        assert client is not None
        mock_langfuse.assert_called_once()
        _, kwargs = mock_langfuse.call_args
        assert kwargs.get("environment") == "staging"
    LangfuseTracer.reset()


def test_langfuse_trace_run_metadata_includes_environment() -> None:
    """LangfuseTracer.trace_run should include environment in metadata."""
    LangfuseTracer.reset()
    mock_client = MagicMock()
    run_obs = MagicMock()
    mock_client.start_as_current_observation.return_value.__enter__.return_value = (
        run_obs
    )

    settings = Settings(environment="production-sim")
    with (
        patch("langfuse.propagate_attributes") as mock_prop,
        patch.object(LangfuseTracer, "get_client", return_value=mock_client),
    ):
        mock_prop.return_value.__enter__ = MagicMock()
        mock_prop.return_value.__exit__ = MagicMock()

        with LangfuseTracer.trace_run("run-env-test", settings=settings) as scope:
            assert scope is not None
            assert scope.environment == "production-sim"

        _, kwargs = mock_prop.call_args
        assert kwargs.get("environment") == "production-sim"
        metadata = kwargs.get("metadata", {})
        assert metadata.get("environment") == "production-sim"
    LangfuseTracer.reset()
