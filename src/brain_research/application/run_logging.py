"""Best-effort per-research-iteration JSONL runtime logging."""

from __future__ import annotations

import contextvars
import json
import re
import threading
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

_ACTIVE_RUN_LOG: contextvars.ContextVar["RunLog | None"] = contextvars.ContextVar(
    "active_run_log", default=None
)
_SECRET_KEY = re.compile(
    r"(authorization|api[_-]?key|access[_-]?token|refresh[_-]?token|password|passwd|secret|cookie|set-cookie)",
    re.IGNORECASE,
)
_BEARER = re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/=-]+")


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
            pass
    if hasattr(value, "dict"):
        try:
            return safe_value(value.dict())
        except Exception:
            pass
    return str(value)


class RunLog:
    """Append-only JSONL writer that never interrupts application execution."""

    def __init__(self, trace_id: str, run_id: str = "", iteration_id: str = "") -> None:
        self.trace_id = trace_id
        self.run_id = run_id
        self.iteration_id = iteration_id
        root = Path(__file__).resolve().parents[3] / "logs"
        self.path: Path | None = None
        self._lock = threading.Lock()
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
            pass

    def write(self, event: str, **fields: Any) -> None:
        self._write_raw(
            {
                "event": event,
                "timestamp": datetime.now(UTC).isoformat(),
                "trace_id": self.trace_id,
                "run_id": self.run_id,
                "iteration_id": self.iteration_id,
                **fields,
            }
        )


def get_run_log(state: Any = None) -> RunLog | None:
    """Return active log, initializing one from graph state when available."""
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
    return _ACTIVE_RUN_LOG.set(log)


def reset_run_log(token: contextvars.Token[RunLog | None]) -> None:
    _ACTIVE_RUN_LOG.reset(token)


def active_run_log() -> RunLog | None:
    return _ACTIVE_RUN_LOG.get()
