"""Shared test fixtures."""

from __future__ import annotations

import json
import os
from collections.abc import Generator
from pathlib import Path
from typing import Any

import pytest

from brain_research.application.tracing_core import LangfuseTracer
from brain_research.domain.alpha import default_catalog
from brain_research.domain.alpha_default_catalog import BrainCatalog
from brain_research.domain.models_execution import SimulationResult, SubmissionRecord
from brain_research.persistence.checkpoint import sqlite_checkpointer


@pytest.fixture(scope="session", autouse=True)
def isolate_test_telemetry() -> Generator[None, None, None]:
    """Isolate Langfuse telemetry so test runs never send network requests."""
    old_enabled = os.environ.get("LANGFUSE_ENABLED")
    old_pub = os.environ.get("LANGFUSE_PUBLIC_KEY")
    old_sec = os.environ.get("LANGFUSE_SECRET_KEY")

    os.environ["LANGFUSE_ENABLED"] = "false"
    os.environ.pop("LANGFUSE_PUBLIC_KEY", None)
    os.environ.pop("LANGFUSE_SECRET_KEY", None)
    LangfuseTracer.reset()
    try:
        yield
    finally:
        LangfuseTracer.reset()
        if old_enabled is not None:
            os.environ["LANGFUSE_ENABLED"] = old_enabled
        else:
            os.environ.pop("LANGFUSE_ENABLED", None)
        if old_pub is not None:
            os.environ["LANGFUSE_PUBLIC_KEY"] = old_pub
        if old_sec is not None:
            os.environ["LANGFUSE_SECRET_KEY"] = old_sec


@pytest.fixture(scope="session", autouse=True)
def single_research_lane() -> Generator[None, None, None]:
    """Default Settings() to one research lane so loop tests see a single sequential loop."""
    old_lanes = os.environ.get("RESEARCH_PARALLEL_LANES")
    os.environ["RESEARCH_PARALLEL_LANES"] = "1"
    try:
        yield
    finally:
        if old_lanes is not None:
            os.environ["RESEARCH_PARALLEL_LANES"] = old_lanes
        else:
            os.environ.pop("RESEARCH_PARALLEL_LANES", None)


@pytest.fixture(scope="session", autouse=True)
def isolate_test_database() -> Generator[None, None, None]:
    """Isolate DATABASE_URL so any Settings() instantiated in tests defaults to in-memory SQLite."""
    old_db_url = os.environ.get("DATABASE_URL")
    os.environ["DATABASE_URL"] = "sqlite:///:memory:"
    try:
        yield
    finally:
        if old_db_url is not None:
            os.environ["DATABASE_URL"] = old_db_url
        else:
            os.environ.pop("DATABASE_URL", None)


@pytest.fixture(scope="session", autouse=True)
def isolate_test_vector_store() -> Generator[None, None, None]:
    """Isolate VECTOR_STORE_PATH so tests use in-memory Qdrant and never lock the live runtime vector DB."""
    old_vec_path = os.environ.get("VECTOR_STORE_PATH")
    os.environ["VECTOR_STORE_PATH"] = ":memory:"
    try:
        yield
    finally:
        if old_vec_path is not None:
            os.environ["VECTOR_STORE_PATH"] = old_vec_path
        else:
            os.environ.pop("VECTOR_STORE_PATH", None)


@pytest.fixture(autouse=True)
def isolate_test_external_calls(
    request: pytest.FixtureRequest,
) -> Generator[None, None, None]:
    """Prevent accidental network calls to WorldQuant OS PnL sync, LLM /models, and heavy vector indexing in tests."""
    from unittest.mock import patch

    is_vector_test = any(
        name in request.node.nodeid
        for name in (
            "test_vector_store.py",
            "test_vector_rag_refinement.py",
            "test_decision56_vector_rag_hypotheses.py",
            "test_vector_field_retrieval.py",
        )
    )
    stub_vector_results = [
        {
            "id": 0,
            "score": 0.92,
            "name": "close",
            "category": "price",
            "description": "Daily closing price",
            "field_role": "price",
            "data_type": "matrix",
            "is_event": False,
            "coverage": 1.0,
            "delay": 1,
            "region": "USA",
            "universe": "TOP3000",
            "payload": {
                "name": "close",
                "field_name": "close",
                "category": "price",
                "description": "Daily closing price",
                "field_role": "price",
                "data_type": "matrix",
                "is_event": False,
                "coverage": 1.0,
                "delay": 1,
                "region": "USA",
                "universe": "TOP3000",
            },
        }
    ]
    with (
        patch(
            "brain_research.adapters.direct_api.BrainDirectApiAdapter.sync_os_daily_pnl",
            return_value=0,
        ),
        patch(
            "brain_research.application.llm.OpenAICompatibleClient.models",
            return_value=[
                "gemini-2.0-flash",
                "gemini-2.0-flash-high",
                "gemini-3.7-flash-high",
                "claude-3-5-sonnet",
            ],
        ),
    ):
        if is_vector_test:
            yield
        else:
            with patch(
                "brain_research.adapters.vector_store.search_vector_datafields",
                return_value=stub_vector_results,
            ):
                yield


FIXTURES = Path(__file__).parent / "fixtures"


def pytest_addoption(parser: pytest.Parser) -> None:
    """Add custom command-line options."""
    parser.addoption(
        "--live",
        action="store_true",
        default=False,
        help="Run live contract probe tests against external endpoints",
    )


def pytest_collection_modifyitems(
    config: pytest.Config, items: list[pytest.Item]
) -> None:
    """Skip tests marked with 'live' by default unless explicitly enabled."""
    live_enabled = (
        config.getoption("--live", False)
        or os.environ.get("WQB_LIVE_TESTS_ENABLED", "").lower() in ("true", "1", "yes")
        or os.environ.get("RUN_LIVE_CONTRACT_TESTS", "").lower() in ("true", "1", "yes")
    )
    if not live_enabled:
        skip_live = pytest.mark.skip(
            reason=(
                "Live contract test skipped by default "
                "(enable with --live or WQB_LIVE_TESTS_ENABLED=true)"
            )
        )
        for item in items:
            if "live" in item.keywords:
                item.add_marker(skip_live)


@pytest.fixture
def sqlite_saver(tmp_path: Path):
    """Use a real SQLite LangGraph checkpointer for restart acceptance tests."""

    with sqlite_checkpointer(str(tmp_path / "checkpoints.sqlite")) as saver:
        yield saver


def _load_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


@pytest.fixture(scope="session")
def default_brain_catalog() -> BrainCatalog:
    """Session-scoped default catalog fixture to avoid repeated instantiation."""
    return default_catalog()


@pytest.fixture(scope="session")
def successful_simulation() -> SimulationResult:
    return SimulationResult.model_validate(
        _load_json(FIXTURES / "browser" / "simulation_success.json")
    )


@pytest.fixture(scope="session")
def successful_submission() -> SubmissionRecord:
    return SubmissionRecord.model_validate(
        _load_json(FIXTURES / "submission" / "success.json")
    )
