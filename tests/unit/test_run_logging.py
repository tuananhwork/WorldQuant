"""Tests for local research-run JSONL logging."""

import json

from brain_research.application.run_logging import (
    RunLog,
    active_run_log,
    get_run_log,
    is_file_logging_enabled,
    safe_value,
)
from brain_research.application.tracing import traced_graph_node


def test_safe_value_redacts_credentials_but_preserves_research_text() -> None:
    value = safe_value(
        {
            "prompt": "research access_token=abc",
            "password": "secret",
            "Authorization": "Bearer xyz",
            "candidate": {"expression": "rank(signal)"},
        }
    )
    assert value["password"] == "[REDACTED]"
    assert value["Authorization"] == "[REDACTED]"
    assert value["candidate"]["expression"] == "rank(signal)"
    assert "[REDACTED]" in value["prompt"]
    assert "abc" not in value["prompt"]


def test_file_logging_disabled_by_default(tmp_path, monkeypatch) -> None:
    monkeypatch.delenv("RUN_FILE_LOGGING_ENABLED", raising=False)
    monkeypatch.delenv("ENABLE_FILE_LOGGING", raising=False)
    assert is_file_logging_enabled() is False

    log = RunLog("trace-disabled", "run-1", "iter-1")
    assert log.path is None
    log.write("sample", foo="bar")

    assert get_run_log({"run_id": "r1", "iteration_id": "i1"}) is None
    assert active_run_log() is None


def test_run_log_writes_jsonl_with_safe_filename(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("RUN_FILE_LOGGING_ENABLED", "true")
    import brain_research.application.run_logging as module

    monkeypatch.setattr(
        module.Path,
        "resolve",
        lambda self: tmp_path / "src" / "brain_research" / "run_logging.py",
    )
    log = RunLog("trace/id", "run", "iteration")
    log.write("sample", content={"api_key": "secret", "value": "raw"})
    assert log.path is not None
    assert log.path.parent == tmp_path.parent / "logs"
    rows = [json.loads(line) for line in log.path.read_text().splitlines()]
    assert rows[1]["content"] == {"api_key": "[REDACTED]", "value": "raw"}
    assert "/" not in log.path.name


def test_traced_node_logs_full_input_and_merged_output(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("RUN_FILE_LOGGING_ENABLED", "true")
    import brain_research.application.run_logging as module

    monkeypatch.setattr(
        module.Path,
        "resolve",
        lambda self: tmp_path / "src" / "brain_research" / "run_logging.py",
    )
    from brain_research.application.run_logging import activate_run_log, reset_run_log

    log = RunLog("trace-1", "run-1", "iter-1")
    token = activate_run_log(log)
    try:
        node = traced_graph_node("sample")(lambda state: {"new_value": "result"})
        result = node(
            {"run_id": "run-1", "iteration_id": "iter-1", "existing": "input"}
        )
    finally:
        reset_run_log(token)
    rows = [json.loads(line) for line in log.path.read_text().splitlines()]
    start = next(row for row in rows if row["event"] == "node_start")
    end = next(row for row in rows if row["event"] == "node_end")
    assert start["input_state"]["existing"] == "input"
    assert end["output_delta"]["new_value"] == "result"
    assert end["output_state"]["existing"] == "input"
    assert result["new_value"] == "result"


def test_trace_iteration_logs_without_langfuse(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("RUN_FILE_LOGGING_ENABLED", "true")
    import brain_research.application.run_logging as logging_module
    from brain_research.application.tracing_core import LangfuseTracer

    monkeypatch.setattr(
        logging_module.Path,
        "resolve",
        lambda self: tmp_path / "src" / "brain_research" / "run_logging.py",
    )
    monkeypatch.setattr(
        LangfuseTracer, "get_client", classmethod(lambda cls, settings=None: None)
    )
    with LangfuseTracer.trace_iteration("run-x", "iter-x"):
        active = logging_module.active_run_log()
        assert active is not None
        active.write("research_event", payload={"result": "full"})
    assert logging_module.active_run_log() is None
    log_paths = list((tmp_path.parent / "logs").glob("*.log"))
    rows_by_file = [
        [json.loads(line) for line in path.read_text().splitlines()]
        for path in log_paths
    ]
    rows = next(
        items
        for items in rows_by_file
        if any(row.get("run_id") == "run-x" for row in items)
    )
    event_names = [row["event"] for row in rows]
    assert event_names[0] == "iteration_start"
    assert "iteration_context" in event_names
    assert "research_event" in event_names
    assert event_names[-1] == "iteration_end"
    assert rows[-1]["status"] == "COMPLETED"
