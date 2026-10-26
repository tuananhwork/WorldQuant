"""Best-effort per-research-iteration JSONL runtime logging."""

from __future__ import annotations

import contextvars
import json
import logging
import os
import re
import threading
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)


_ACTIVE_RUN_LOG: contextvars.ContextVar["RunLog | None"] = contextvars.ContextVar(
    "active_run_log", default=None
)


def is_file_logging_enabled() -> bool:
    """Return whether run logging to disk files is explicitly enabled.

    By default, file logging is completely disabled (ADR-157) in favor of Langfuse REST API
    observability and SQLite domain persistence to eliminate redundant disk I/O and log explosion.
    """
    val = os.getenv("RUN_FILE_LOGGING_ENABLED") or os.getenv("ENABLE_FILE_LOGGING")
    if val is not None:
        return val.strip().lower() in ("1", "true", "yes", "on")
    try:
        from brain_research.config import Settings

        return bool(getattr(Settings(), "enable_file_logging", False))
    except Exception:
        return False


_SECRET_KEY = re.compile(
    r"(authorization|api[_-]?key|access[_-]?token|refresh[_-]?token|password|passwd|secret|cookie|set-cookie)",
    re.IGNORECASE,
)
_BEARER = re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/=-]+")


def prune_state_for_logging(state: Any) -> Any:
    """Prune bulky state fields (like thousands of catalog fields and memory logs) to prevent log explosion."""
    if not isinstance(state, dict):
        if hasattr(state, "model_dump"):
            try:
                state = state.model_dump(mode="json")
            except Exception:
                return state
        elif hasattr(state, "dict"):
            try:
                state = state.dict()
            except Exception:
                return state
        else:
            return state

    if not isinstance(state, dict):
        return state

    pruned = dict(state)
    # 1. Prune bulky catalog
    if "catalog" in pruned:
        cat = pruned["catalog"]
        if isinstance(cat, dict):
            fields = cat.get("fields", [])
            operators = cat.get("operators", [])
            pruned["catalog"] = {
                "catalog_version": cat.get("catalog_version"),
                "field_count": len(fields) if isinstance(fields, list) else None,
                "operator_count": len(operators)
                if isinstance(operators, list)
                else None,
            }
        elif hasattr(cat, "catalog_version"):
            pruned["catalog"] = {
                "catalog_version": getattr(cat, "catalog_version", None),
                "field_count": len(getattr(cat, "fields", [])),
            }

    # 2. Prune bulky research memory
    if "research_memory" in pruned:
        mem = pruned["research_memory"]
        if isinstance(mem, dict):
            findings = mem.get("findings", [])
            snapshots = mem.get("snapshots", [])
            pruned["research_memory"] = {
                "findings_count": len(findings) if isinstance(findings, list) else 0,
                "snapshot_count": len(snapshots) if isinstance(snapshots, list) else 0,
            }
        elif hasattr(mem, "findings"):
            pruned["research_memory"] = {
                "findings_count": len(getattr(mem, "findings", [])),
                "snapshot_count": len(getattr(mem, "snapshots", []))
                if hasattr(mem, "snapshots")
                else 0,
            }

    # 3. Prune bulky audit events
    if (
        "audit_events" in pruned
        and isinstance(pruned["audit_events"], list)
        and len(pruned["audit_events"]) > 5
    ):
        total_evts = len(pruned["audit_events"])
        pruned["audit_events"] = [{"total_events": total_evts}] + pruned[
            "audit_events"
        ][-3:]

    # 4. Prune bulky experiments list
    if (
        "experiments" in pruned
        and isinstance(pruned["experiments"], list)
        and len(pruned["experiments"]) > 5
    ):
        total_exps = len(pruned["experiments"])
        pruned["experiments"] = [{"total_experiments": total_exps}] + pruned[
            "experiments"
        ][-3:]

    return pruned


def safe_value(value: Any, key: str = "") -> Any:
    """Convert runtime objects to JSON-compatible data while redacting credentials."""
    if _SECRET_KEY.search(key):
        return "[REDACTED]"
    if isinstance(value, dict):
        return {str(k): safe_value(v, str(k)) for k, v in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [safe_value(item) for item in value]
    if isinstance(value, str):
        value = re.sub(
            r"(?i)(api[_-]?key|access[_-]?token|refresh[_-]?token|password|passwd|secret|cookie)\s*[:=]\s*([^\s,;]+)",
            r"\1=[REDACTED]",
            value,
        )
        return _BEARER.sub("Bearer [REDACTED]", value)
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if hasattr(value, "model_dump"):
        try:
            return safe_value(value.model_dump(mode="json"))
        except Exception:
            logger.debug("Suppressed exception in safe_value()", exc_info=True)
            pass
    if hasattr(value, "dict"):
        try:
            return safe_value(value.dict())
        except Exception:
            logger.debug("Suppressed exception in safe_value()", exc_info=True)
            pass
    return str(value)


class RunLog:
    """Append-only JSONL writer that never interrupts application execution."""

    def __init__(self, trace_id: str, run_id: str = "", iteration_id: str = "") -> None:
        self.trace_id = trace_id
        self.run_id = run_id
        self.iteration_id = iteration_id
        self.path: Path | None = None
        self._lock = threading.Lock()
        if not is_file_logging_enabled():
            return
        root = Path(__file__).resolve().parents[3] / "logs"
        try:
            root.mkdir(mode=0o700, parents=True, exist_ok=True)
            stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S.%fZ")
            safe_id = (
                re.sub(r"[^A-Za-z0-9_.-]", "_", trace_id)[:128] or uuid.uuid4().hex
            )
            self.path = root / f"{stamp}_{safe_id}.log"
            self.path.touch(mode=0o600, exist_ok=False)
            self._write_raw(
                {
                    "event": "iteration_start",
                    "timestamp": datetime.now(UTC).isoformat(),
                    "trace_id": trace_id,
                    "run_id": run_id,
                    "iteration_id": iteration_id,
                }
            )
        except Exception:
            self.path = None

    def _write_raw(self, payload: Any) -> None:
        if self.path is None:
            return
        try:
            line = (
                json.dumps(
                    safe_value(payload),
                    ensure_ascii=False,
                    separators=(",", ":"),
                    default=str,
                )
                + "\n"
            )
            with self._lock:
                fd = self.path.open("a", encoding="utf-8")
                try:
                    fd.write(line)
                    fd.flush()
                finally:
                    fd.close()
        except Exception:
            logger.debug("Suppressed exception in _write_raw()", exc_info=True)
            pass

    def write(self, event: str, **fields: Any) -> None:
        if self.path is None:
            return
        sanitized_fields = dict(fields)
        for state_key in ("input_state", "output_state", "output_delta"):
            if state_key in sanitized_fields:
                sanitized_fields[state_key] = prune_state_for_logging(
                    sanitized_fields[state_key]
                )
        self._write_raw(
            {
                "event": event,
                "timestamp": datetime.now(UTC).isoformat(),
                "trace_id": self.trace_id,
                "run_id": self.run_id,
                "iteration_id": self.iteration_id,
                **sanitized_fields,
            }
        )


def get_run_log(state: Any = None) -> RunLog | None:
    """Return active log, initializing one from graph state when available."""
    if not is_file_logging_enabled():
        return None
    active = _ACTIVE_RUN_LOG.get()
    if active is not None:
        return active
    if not isinstance(state, dict):
        return None
    run_id = str(state.get("run_id") or "")
    iteration_id = str(state.get("iteration_id") or "")
    if not run_id and not iteration_id:
        return None
    trace_context = state.get("trace_context") or {}
    trace_id = (
        str(trace_context.get("trace_id") or uuid.uuid4().hex)
        if isinstance(trace_context, dict)
        else uuid.uuid4().hex
    )
    return RunLog(trace_id, run_id, iteration_id)


def activate_run_log(log: RunLog) -> contextvars.Token[RunLog | None]:
    """Set current logger for nested LLM calls; return context token."""
    if log.path is None:
        return _ACTIVE_RUN_LOG.set(None)
    return _ACTIVE_RUN_LOG.set(log)


def reset_run_log(token: contextvars.Token[RunLog | None]) -> None:
    try:
        _ACTIVE_RUN_LOG.reset(token)
    except Exception:
        logger.debug("Suppressed exception in reset_run_log()", exc_info=True)
        pass


def active_run_log() -> RunLog | None:
    if not is_file_logging_enabled():
        return None
    log = _ACTIVE_RUN_LOG.get()
    if log is not None and log.path is not None:
        return log
    return None
