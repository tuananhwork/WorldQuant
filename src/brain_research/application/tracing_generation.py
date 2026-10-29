"""Tracing generation: _observation_trace_context, trace_context_for_state, GenerationSpanManager."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

from brain_research.application.tracing_names import OBS_CYCLE_PREFIX
from brain_research.application.tracing_summary_helpers import _safe_dict

if TYPE_CHECKING:
    pass

logger = logging.getLogger(__name__)


_AS_ROOT_ATTRIBUTE = "langfuse.internal.as_root"


def keep_under_parent(observation: Any, trace_context: Any | None) -> None:
    """Stop a child span from being treated as the root of its trace.

    The Langfuse SDK marks every span started with an explicit ``trace_context``
    as a trace root, so the server copies its input, output and metadata onto
    the trace and the last node to finish overwrites the iteration summary.
    Spans that have a real parent are children; only the iteration (or run
    summary) observation describes the trace.
    """
    if observation is None or trace_context is None:
        return
    parent = (
        trace_context.get("parent_span_id")
        if isinstance(trace_context, dict)
        else getattr(trace_context, "parent_span_id", None)
    )
    otel_span = getattr(observation, "_otel_span", None)
    if not parent or otel_span is None:
        return
    try:
        otel_span.set_attribute(_AS_ROOT_ATTRIBUTE, False)
    except Exception:
        logger.debug("Suppressed exception in keep_under_parent()", exc_info=True)


def _observation_trace_context(observation: Any) -> Any | None:
    """Build an explicit SDK context for propagation across graph boundaries.

    Safely falls back to root trace if parent_span_id is missing or inactive.
    """
    if isinstance(observation, dict):
        trace_id = observation.get("trace_id")
        observation_id = observation.get("parent_span_id")
    else:
        trace_id = getattr(observation, "trace_id", None)
        observation_id = getattr(observation, "id", None)
    if not trace_id:
        return None
    try:
        from langfuse.types import TraceContext

        if observation_id:
            return TraceContext(
                trace_id=str(trace_id), parent_span_id=str(observation_id)
            )
        return TraceContext(trace_id=str(trace_id))
    except Exception:
        if observation_id:
            return {"trace_id": str(trace_id), "parent_span_id": str(observation_id)}
        return {"trace_id": str(trace_id)}


def trace_context_for_state(observation: Any) -> dict[str, str] | None:
    """Return the serializable trace context carried through LangGraph state."""
    if observation is None:
        return None
    if isinstance(observation, dict):
        trace_id = observation.get("trace_id")
        if not trace_id:
            return None
        res = {"trace_id": str(trace_id)}
        if observation.get("parent_span_id"):
            res["parent_span_id"] = str(observation["parent_span_id"])
        return res
    context = _observation_trace_context(observation)
    if context is None:
        return None
    if isinstance(context, dict):
        trace_id = context.get("trace_id")
        if not trace_id:
            return None
        res = {"trace_id": str(trace_id)}
        if context.get("parent_span_id"):
            res["parent_span_id"] = str(context["parent_span_id"])
        return res
    trace_id = getattr(context, "trace_id", None)
    if not trace_id:
        return None
    res = {"trace_id": str(trace_id)}
    parent_id = getattr(context, "parent_span_id", None)
    if parent_id:
        res["parent_span_id"] = str(parent_id)
    return res


class GenerationSpanManager:
    """Manages Langfuse sub-spans for inner LangGraph evolution generations within an outer harvest cycle."""

    def __init__(self, client: Any, parent_obs: Any) -> None:
        self.client = client
        self.parent_obs = parent_obs
        self.active_gen_id: str | None = None
        self.active_obs_cm: Any | None = None
        self.active_obs: Any | None = None
        self.generations_started: int = 0
        self.generations_closed: int = 0
        self.latest_state: Any = None
        self.best_sharpe: float | None = None

    def get_effective_trace_context(
        self, state: Any, fallback_context: Any
    ) -> dict[str, str] | None:
        """Ensure active generation span matches state's iteration_id, returning trace context pointing to it."""
        if self.client is None or self.parent_obs is None:
            return trace_context_for_state(fallback_context)

        raw_iter = (
            state.get("iteration_id")
            if isinstance(state, dict)
            else getattr(state, "iteration_id", None)
        ) or "iteration-1"
        iter_str = str(raw_iter)

        if self.active_gen_id != iter_str:
            self._transition_to_generation(iter_str, state)

        if self.active_obs is not None:
            return trace_context_for_state(self.active_obs)
        return trace_context_for_state(fallback_context)

    def _transition_to_generation(self, gen_id: str, state: Any) -> None:
        self.close_active(self.latest_state or state)
        self.active_gen_id = gen_id
        self.generations_started += 1
        self.best_sharpe = None

        num_part = (
            gen_id.split("-")[-1]
            if "-" in gen_id and gen_id.split("-")[-1].isdigit()
            else str(self.generations_started)
        )
        gen_name = f"{OBS_CYCLE_PREFIX}{num_part}"

        parent_ctx = trace_context_for_state(self.parent_obs)
        try:
            # Prefer start_observation over start_as_current_observation to avoid
            # attaching context tokens into thread-local contextvars across LangGraph
            # worker thread boundaries.
            if hasattr(self.client, "start_observation") and callable(
                getattr(self.client, "start_observation")
            ):
                self.active_obs = self.client.start_observation(
                    trace_context=parent_ctx,
                    name=gen_name,
                    as_type="chain",
                    input={
                        "generation_id": gen_id,
                        "generation_index": self.generations_started,
                    },
                    metadata={
                        "generation_id": gen_id,
                        "generation_index": self.generations_started,
                    },
                )
                self.active_obs_cm = None
            else:
                self.active_obs_cm = self.client.start_as_current_observation(
                    trace_context=parent_ctx,
                    name=gen_name,
                    as_type="chain",
                    input={
                        "generation_id": gen_id,
                        "generation_index": self.generations_started,
                    },
                    metadata={
                        "generation_id": gen_id,
                        "generation_index": self.generations_started,
                    },
                )
                self.active_obs = self.active_obs_cm.__enter__()

            keep_under_parent(self.active_obs, parent_ctx)
            if self.active_obs is not None and hasattr(self.active_obs, "update"):
                self.active_obs.update(
                    output={"generation_id": gen_id, "status": "RUNNING"}
                )
            if hasattr(self.client, "flush"):
                self.client.flush()
        except Exception:
            self.active_obs = None
            self.active_obs_cm = None

    def record_node_completion(self, state: Any) -> None:
        """Record latest state and update generation metrics."""
        self.latest_state = state
        if isinstance(state, dict):
            sim = _safe_dict(state, "simulation")
            metrics = _safe_dict(sim, "metrics")
            cand_sharpe = metrics.get("sharpe")
            if cand_sharpe is not None:
                try:
                    val = float(cand_sharpe)
                    if self.best_sharpe is None or val > self.best_sharpe:
                        self.best_sharpe = val
                except ValueError, TypeError:
                    pass

    def close_active(self, state: Any = None) -> None:
        if self.active_obs is not None:
            self.generations_closed += 1
            target_state = state if state is not None else self.latest_state
            if hasattr(self.active_obs, "update"):
                try:
                    out_summary: dict[str, Any] = {
                        "generation_id": self.active_gen_id,
                        "status": "COMPLETED",
                    }
                    if self.best_sharpe is not None:
                        out_summary["best_sharpe"] = round(self.best_sharpe, 4)
                    if target_state:
                        dec = (
                            target_state.get("research_decision")
                            if isinstance(target_state, dict)
                            else getattr(target_state, "research_decision", None)
                        )
                        if dec:
                            out_summary["decision"] = str(
                                dec.value if hasattr(dec, "value") else dec
                            )
                        status = (
                            target_state.get("status")
                            if isinstance(target_state, dict)
                            else getattr(target_state, "status", None)
                        )
                        if status:
                            out_summary["status"] = str(
                                status.value if hasattr(status, "value") else status
                            )
                        exp_count = (
                            len(target_state.get("experiments") or [])
                            if isinstance(target_state, dict)
                            else len(getattr(target_state, "experiments", []) or [])
                        )
                        out_summary["experiment_count"] = exp_count
                    message = f"{out_summary['status']} {self.active_gen_id}"
                    if "decision" in out_summary:
                        message += f" -> {out_summary['decision']}"
                    if self.best_sharpe is not None:
                        message += f" | best sharpe {self.best_sharpe:.2f}"
                    self.active_obs.update(output=out_summary, status_message=message)
                except Exception:
                    logger.debug(
                        "Suppressed exception in close_active()", exc_info=True
                    )
                    pass
            if self.active_obs_cm is not None:
                try:
                    self.active_obs_cm.__exit__(None, None, None)
                except Exception:
                    logger.debug(
                        "Suppressed exception in close_active()", exc_info=True
                    )
                    pass
            elif hasattr(self.active_obs, "end") and callable(
                getattr(self.active_obs, "end")
            ):
                try:
                    self.active_obs.end()
                except Exception:
                    logger.debug(
                        "Suppressed exception in close_active()", exc_info=True
                    )
                    pass
            self.active_obs = None
            self.active_obs_cm = None
