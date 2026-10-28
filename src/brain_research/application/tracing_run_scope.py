"""Run-level trace attributes shared by every harvest-cycle trace of one run.

A research run is not one long Langfuse trace. Each harvest cycle is its own
trace (``worldquant.iteration``) and every cycle of every parallel lane shares
the run's ``session_id``, so the Langfuse Sessions view shows the whole run as
one timeline. :class:`RunTraceScope` carries those attributes from
``LangfuseTracer.trace_run`` down to ``trace_iteration`` and collects the
run output that is published as a short ``worldquant.run_summary`` trace when
the run ends.
"""

from __future__ import annotations

import re
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Any

DEFAULT_TRACE_TAGS: tuple[str, ...] = ("worldquant", "langgraph", "alpha-research")

# Langfuse coerces propagated metadata values to strings and drops values over
# 200 characters; propagated keys are copied onto *every* observation, so only
# a few short correlation ids are propagated.
_PROPAGATED_KEYS: tuple[str, ...] = (
    "run_id",
    "base_run_id",
    "iteration_id",
    "lane",
    "environment",
    "release",
    "version",
    "wqb_adapter_mode",
)
_MAX_PROPAGATED_VALUE = 200

_LANE_SUFFIX = re.compile(r"^(?P<base>.+)-lane(?P<lane>\d+)$")


def split_lane_run_id(run_id: str) -> tuple[str, int | None]:
    """``("<base>", N)`` for a lane run id ``<base>-laneN``, else ``(run_id, None)``."""
    match = _LANE_SUFFIX.match(run_id)
    if match is None:
        return run_id, None
    return match.group("base"), int(match.group("lane"))


def propagated_metadata(metadata: dict[str, Any]) -> dict[str, str]:
    """The short string correlation ids safe to propagate to every observation."""
    out: dict[str, str] = {}
    for key in _PROPAGATED_KEYS:
        value = metadata.get(key)
        if value is None:
            continue
        text = str(value)
        if len(text) <= _MAX_PROPAGATED_VALUE:
            out[key] = text
    return out


@dataclass
class RunTraceScope:
    """Trace attributes of one run plus the output of its summary trace."""

    run_id: str
    session_id: str
    user_id: str
    version: str
    environment: str
    tags: list[str]
    metadata: dict[str, Any]
    lane: int | None = None
    output: dict[str, Any] = field(default_factory=dict)
    level: str | None = None
    status_message: str | None = None

    def update(
        self,
        output: dict[str, Any] | None = None,
        level: str | None = None,
        status_message: str | None = None,
        **_: Any,
    ) -> None:
        """Observation-like update so callers can treat the scope as the run span."""
        if output:
            self.output.update(output)
        if level is not None:
            self.level = level
        if status_message is not None:
            self.status_message = status_message


_ACTIVE_RUN_SCOPE: ContextVar[RunTraceScope | None] = ContextVar(
    "worldquant_langfuse_run_scope", default=None
)


def active_run_scope() -> RunTraceScope | None:
    """The run scope of the current thread, if a run is being traced."""
    return _ACTIVE_RUN_SCOPE.get()
