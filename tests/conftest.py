"""Shared test fixtures."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import pytest

from brain_research.domain.alpha import BrainCatalog, default_catalog
from brain_research.domain.models import SimulationResult, SubmissionRecord
from brain_research.persistence.checkpoint import sqlite_checkpointer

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
