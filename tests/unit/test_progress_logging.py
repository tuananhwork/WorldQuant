"""Run progress lines must be one bounded line per event and safe to leave on."""

import logging

from brain_research.cli.logging_setup import (
    PROGRESS_LOGGER_NAME,
    configure_cli_logging,
)
from brain_research.domain.run_events import format_progress_line


def test_progress_line_is_single_bounded_line_with_diagnostics() -> None:
    line = format_progress_line(
        run_id="run-34d8b2ad-86df-4327-bbb1-807d6bcec668",
        node="expression_agent",
        event_type="GENERATION_BLOCKED",
        payload={
            "reason": "NO_VALID_GENERATION_CANDIDATE",
            "rejection_reasons": {"invalid_syntax": 3},
            "event_hash": "h" * 64,
            "previous_hash": "p" * 64,
            "selected_prompt_fields": [f"field_{i}" for i in range(500)],
        },
        elapsed_seconds=282.4,
    )

    assert "\n" not in line
    assert len(line) <= 400
    for expected in ("run-34d8b2ad", "expression_agent", "GENERATION_BLOCKED"):
        assert expected in line
    assert "NO_VALID_GENERATION_CANDIDATE" in line
    assert "282" in line
    assert "h" * 64 not in line and "field_499" not in line


def test_progress_line_without_elapsed_or_payload_is_still_valid() -> None:
    line = format_progress_line(
        run_id="run-abc", node="load_policy", event_type="POLICY_LOADED", payload={}
    )

    assert "load_policy" in line and "POLICY_LOADED" in line


def test_configure_cli_logging_is_idempotent(monkeypatch) -> None:
    monkeypatch.delenv("RESEARCH_PROGRESS_LOG", raising=False)
    progress = logging.getLogger(PROGRESS_LOGGER_NAME)
    for handler in list(progress.handlers):
        progress.removeHandler(handler)

    configure_cli_logging()
    configure_cli_logging()

    assert len(progress.handlers) == 1
    assert progress.isEnabledFor(logging.INFO)
    assert progress.propagate is False


def test_progress_logging_can_be_switched_off(monkeypatch) -> None:
    monkeypatch.setenv("RESEARCH_PROGRESS_LOG", "off")
    progress = logging.getLogger(PROGRESS_LOGGER_NAME)
    for handler in list(progress.handlers):
        progress.removeHandler(handler)

    configure_cli_logging()

    assert not progress.isEnabledFor(logging.INFO)
