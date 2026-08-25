"""Shared test fixtures."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from brain_research.domain.models import SimulationResult, SubmissionRecord
from brain_research.persistence.checkpoint import sqlite_checkpointer

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture
def sqlite_saver(tmp_path: Path):
    """Use a real SQLite LangGraph checkpointer for restart acceptance tests."""

    with sqlite_checkpointer(str(tmp_path / "checkpoints.sqlite")) as saver:
        yield saver


def _load_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


@pytest.fixture
def successful_simulation() -> SimulationResult:
    return SimulationResult.model_validate(
        _load_json(FIXTURES / "browser" / "simulation_success.json")
    )


@pytest.fixture
def successful_submission() -> SubmissionRecord:
    return SubmissionRecord.model_validate(
        _load_json(FIXTURES / "submission" / "success.json")
    )
