"""Langfuse observability integration for WorldQuant Brain research workflow."""

from __future__ import annotations

import logging
from contextlib import contextmanager
from contextvars import Token
from typing import TYPE_CHECKING, Any, Callable, Generator

from brain_research.application.tracing_core import (
    _ACTIVE_GENERATION_MANAGER,
    _ACTIVE_TRACE_CONTEXT,
    LangfuseTracer,
)
from brain_research.application.tracing_generation import (
    _observation_trace_context,
    trace_context_for_state,
)
from brain_research.application.tracing_summaries import (
    _extract_node_output_summary,
    _extract_node_trace_metadata,
)
from brain_research.application.tracing_summaries_input import (
    _extract_node_input_summary,
)
from brain_research.application.tracing_summary_helpers import _safe_dict, _safe_get
from brain_research.config import Settings, load_settings
from brain_research.domain.run_events import register_active_trace_context_provider

if TYPE_CHECKING:
    from brain_research.domain.run_state import GraphState

logger = logging.getLogger(__name__)


def _configure_opentelemetry_context_safety() -> None:
    """Protect OpenTelemetry context detachment across LangGraph thread/task boundaries.

    In concurrent and threadpool execution (e.g. LangGraph BackgroundExecutor),
    OpenTelemetry context tokens created in one task/thread may be detached in
    another when spans or context managers unwind across worker boundaries.
    This safely suppresses spurious 'ValueError: Token was created in a different Context'
    exceptions in OpenTelemetry's runtime context handler.
    """
    try:
        import logging

        import opentelemetry.context

        class _OtelContextDetachFilter(logging.Filter):
            def filter(self, record: logging.LogRecord) -> bool:
                if (
                    record.exc_info
                    and len(record.exc_info) > 1
                    and isinstance(record.exc_info[1], ValueError)
                ):
                    if "was created in a different Context" in str(record.exc_info[1]):
                        return False
                if "Failed to detach context" in record.getMessage():
                    return False
                return True

        otel_logger = logging.getLogger("opentelemetry.context")
        if not any(
            isinstance(f, _OtelContextDetachFilter) for f in otel_logger.filters
        ):
            otel_logger.addFilter(_OtelContextDetachFilter())

        orig_detach = opentelemetry.context.detach
        if getattr(orig_detach, "__name__", "") != "_safe_otel_detach":

            def _safe_otel_detach(token: Any) -> None:
                try:
                    opentelemetry.context._RUNTIME_CONTEXT.detach(token)
                except ValueError as val_err:
                    if "was created in a different Context" in str(val_err):
                        return
                    orig_detach(token)
                except Exception:
                    orig_detach(token)

            opentelemetry.context.detach = _safe_otel_detach
    except Exception:
        logger.debug(
            "Suppressed exception in _configure_opentelemetry_context_safety()",
            exc_info=True,
        )
        pass


_configure_opentelemetry_context_safety()


def get_active_trace_context() -> dict[str, str] | None:
    """Return the current active trace context dictionary from ContextVar if set."""
    act = _ACTIVE_TRACE_CONTEXT.get()
    if act is None:
        return None
    return trace_context_for_state(act)


register_active_trace_context_provider(get_active_trace_context)


@contextmanager
def set_active_trace_context(trace_context: Any | None) -> Generator[None, None, None]:
    """Activate trace_context in ContextVar for the current execution block/thread."""
    token: Token[Any | None] | None = None
    if trace_context is not None:
        context = _observation_trace_context(trace_context) or trace_context
        token = _ACTIVE_TRACE_CONTEXT.set(context)
    try:
        yield
    finally:
        if token is not None:
            try:
                _ACTIVE_TRACE_CONTEXT.reset(token)
            except Exception:
                logger.debug(
                    "Suppressed exception in set_active_trace_context()", exc_info=True
                )
                pass


def _get_model_pricing_matrix(
    settings: Settings | None = None,
) -> dict[str, dict[str, float]]:
    """Return dynamic model pricing table loaded from central configuration."""
    cfg = settings or load_settings()
    gemini_in = cfg.pricing_gemini_prompt_per_1m / 1_000_000
    gemini_out = cfg.pricing_gemini_completion_per_1m / 1_000_000
    gpt_in = cfg.pricing_gpt_prompt_per_1m / 1_000_000
    gpt_out = cfg.pricing_gpt_completion_per_1m / 1_000_000
    claude_in = cfg.pricing_claude_prompt_per_1m / 1_000_000
    claude_out = cfg.pricing_claude_completion_per_1m / 1_000_000

    return {
        "gemini-3.7-flash-high": {"input": gemini_in, "output": gemini_out},
        "gemini-2.5-flash": {"input": gemini_in, "output": gemini_out},
        "gemini-2.0-flash": {"input": 0.10 / 1_000_000, "output": 0.40 / 1_000_000},
        "gemini-1.5-flash": {"input": 0.075 / 1_000_000, "output": 0.30 / 1_000_000},
        "gemini-1.5-pro": {"input": 1.25 / 1_000_000, "output": 5.00 / 1_000_000},
        "gpt-4o": {"input": gpt_in, "output": gpt_out},
        "gpt-4o-mini": {"input": gemini_in, "output": gemini_out},
        "claude-3-5-sonnet": {"input": claude_in, "output": claude_out},
        "claude-3-5-haiku": {"input": 0.80 / 1_000_000, "output": 4.00 / 1_000_000},
        "default": {"input": gemini_in, "output": gemini_out},
    }


def compute_model_cost(
    model: str,
    prompt_tokens: int = 0,
    completion_tokens: int = 0,
    settings: Settings | None = None,
) -> dict[str, float]:
    """Compute input, output, and total costs in USD based on token counts from config."""
    pricing_matrix = _get_model_pricing_matrix(settings)
    normalized = model.lower().split("/")[-1].strip() if model else "default"
    pricing = pricing_matrix.get(normalized)
    if not pricing:
        for key, p in pricing_matrix.items():
            if key in normalized:
                pricing = p
                break
    if not pricing:
        pricing = pricing_matrix["default"]
    input_cost = prompt_tokens * pricing["input"]
    output_cost = completion_tokens * pricing["output"]
    return {
        "input": input_cost,
        "output": output_cost,
        "total": input_cost + output_cost,
    }


def traced_graph_route(
    name: str,
    fn: Callable[..., str],
) -> Callable[..., str]:
    """Trace a LangGraph conditional-edge decision with bounded lineage data."""

    global GraphState
    from brain_research.domain.run_state import GraphState

    def wrapped(state: GraphState, *args: Any, **kwargs: Any) -> str:
        events = _safe_get(state, "audit_events", []) or []
        last_event = events[-1] if isinstance(events, list) and events else None
        input_data = {
            "status": _safe_get(state, "status"),
            "current_node": _safe_get(state, "current_node"),
            "candidate_id": _safe_get(_safe_get(state, "candidate"), "candidate_id"),
            "last_event_type": _safe_get(last_event, "event_type"),
        }
        metadata = {
            "route": name,
            **{
                key: _safe_get(state, key)
                for key in ("run_id", "iteration_id")
                if _safe_get(state, key) is not None
            },
        }
        with LangfuseTracer.trace_span(
            f"route:{name}",
            input_data=input_data,
            metadata=metadata,
            trace_context=_safe_get(state, "trace_context"),
        ) as obs:
            target = fn(state, *args, **kwargs)
            if obs is not None and hasattr(obs, "update"):
                try:
                    obs.update(
                        output={
                            "route": str(target),
                            "status": _safe_get(state, "status"),
                            "last_event_type": input_data["last_event_type"],
                        }
                    )
                except Exception:
                    logger.debug("Suppressed exception in wrapped()", exc_info=True)
                    pass
            return target

    return wrapped


def _merge_state(state: GraphState, result: GraphState) -> GraphState:
    """The node result overlaid on its input state (when both are plain dicts)."""
    if isinstance(state, dict) and isinstance(result, dict):
        return {**state, **result}
    return result


def _refresh_terminal_summary(
    name: str, result: GraphState, merged_result: GraphState
) -> None:
    """Rebuild the terminal summary from the merged state.

    ``_with_event`` creates the summary before a node applies its final
    status/candidate delta, so the span would otherwise report the pre-terminal
    candidate disposition.
    """
    if not (isinstance(result, dict) and result.get("terminal_summary")):
        return
    try:
        from brain_research.domain.run_state import (
            GraphStateModel,
            make_terminal_summary,
        )

        summary = _safe_dict(result, "terminal_summary")
        result["terminal_summary"] = make_terminal_summary(
            GraphStateModel.from_state(merged_result),
            terminal_gate=str(summary.get("terminal_gate") or name),
            terminal_reason=str(summary.get("terminal_reason") or "TERMINAL"),
            candidate_disposition=summary.get("candidate_disposition"),
            decision=summary.get("decision"),
            field_gate_status=summary.get("field_gate_status"),
            simulation_status=summary.get("simulation_status"),
            evaluation_status=summary.get("evaluation_status"),
            metrics_completeness=str(summary.get("metrics_completeness") or "unknown"),
            submission_status=summary.get("submission_status"),
        ).model_dump(mode="json")
        merged_result["terminal_summary"] = result["terminal_summary"]
    except Exception:
        logger.debug("Suppressed exception in wrapped()", exc_info=True)


def _state_trace_id(state: GraphState, obs: Any) -> Any:
    """Trace id from the state's trace context, falling back to the observation."""
    trace_ctx = (
        state.get("trace_context")
        if isinstance(state, dict)
        else getattr(state, "trace_context", None)
    )
    target_trace_id = None
    if isinstance(trace_ctx, dict):
        target_trace_id = trace_ctx.get("trace_id")
    elif trace_ctx is not None:
        target_trace_id = getattr(trace_ctx, "trace_id", None)
    if not target_trace_id and obs is not None:
        target_trace_id = getattr(obs, "trace_id", None)
    return target_trace_id


_NUMERIC_EVALUATION_SCORES = (
    ("sharpe_ratio", "sharpe"),
    ("fitness", "fitness"),
    ("turnover", "turnover"),
    ("max_drawdown", "max_drawdown"),
    ("margin", "margin"),
)


def _record_evaluation_scores(
    output_summary: dict[str, Any], trace_id: Any, obs_id: Any
) -> None:
    """Publish the evaluation metrics and verdict as Langfuse scores."""
    for score_name, key in _NUMERIC_EVALUATION_SCORES:
        value = output_summary.get(key)
        if value is not None:
            LangfuseTracer.record_score(
                name=score_name,
                value=float(value),
                data_type="NUMERIC",
                trace_id=trace_id,
                observation_id=obs_id,
            )
    verdict = output_summary.get("verdict")
    if verdict is not None:
        LangfuseTracer.record_score(
            name="evaluation_verdict",
            value=str(verdict),
            data_type="CATEGORICAL",
            trace_id=trace_id,
            observation_id=obs_id,
        )
    passed = output_summary.get("passed")
    if passed is not None:
        LangfuseTracer.record_score(
            name="evaluation_passed",
            value=bool(passed),
            data_type="BOOLEAN",
            trace_id=trace_id,
            observation_id=obs_id,
        )


def _evaluation_tags(
    state: GraphState, merged_result: GraphState, output_summary: dict[str, Any]
) -> list[str]:
    """Searchable quantitative tags (verdict, Sharpe, alpha id) for an evaluate span."""
    cand_obj = _safe_dict(merged_result, "candidate") or _safe_dict(state, "candidate")
    eval_obj = _safe_dict(merged_result, "evaluation") or _safe_dict(
        state, "evaluation"
    )
    sim_obj = _safe_dict(merged_result, "simulation") or _safe_dict(state, "simulation")
    alpha_id = (
        _safe_get(cand_obj, "alpha_id")
        or _safe_get(sim_obj, "alpha_id")
        or _safe_get(eval_obj, "alpha_id")
        or _safe_get(cand_obj, "candidate_id")
    )
    tags: list[str] = []
    passed = output_summary.get("passed")
    if passed is True:
        tags.append("PASSED")
    elif passed is False:
        tags.append("REJECTED")
    sharpe = output_summary.get("sharpe")
    if sharpe is not None:
        try:
            tags.append(f"sharpe:{float(sharpe):.2f}")
        except Exception:
            tags.append(f"sharpe:{sharpe}")
    if alpha_id:
        tags.append(f"alpha:{alpha_id}")
    return tags


def _update_node_observation(
    obs: Any,
    name: str,
    state: GraphState,
    result: GraphState,
    node_meta: dict[str, Any],
) -> None:
    """Attach the output summary (and evaluation scores/tags) to the node span."""
    try:
        merged_result = _merge_state(state, result)
        _refresh_terminal_summary(name, result, merged_result)
        output_summary = _extract_node_output_summary(name, merged_result)
        if name == "evaluate" and not merged_result.get("batch_summary"):
            _record_evaluation_scores(
                output_summary,
                _state_trace_id(state, obs),
                getattr(obs, "id", None),
            )
            tags = _evaluation_tags(state, merged_result, output_summary)
            if tags:
                output_summary["tags"] = tags
                node_meta["tags"] = tags
        obs.update(output=output_summary, metadata=node_meta)
    except Exception:
        logger.debug("Suppressed exception in wrapped()", exc_info=True)


def traced_graph_node(
    name: str,
    as_type: str = "span",
) -> Callable[[Callable[[GraphState], GraphState]], Callable[[GraphState], GraphState]]:
    """Decorator to wrap a LangGraph node function in a Langfuse observation."""

    def decorator(
        fn: Callable[[GraphState], GraphState],
    ) -> Callable[[GraphState], GraphState]:
        def wrapped(state: GraphState) -> GraphState:
            import time

            from brain_research.application.run_logging import get_run_log

            run_log = get_run_log(state)
            started_at = time.monotonic()
            if run_log is not None:
                run_log.write("node_start", node=name, input_state=state)
            input_summary = _extract_node_input_summary(name, state)
            state_trace_ctx = (
                state.get("trace_context")
                if isinstance(state, dict)
                else getattr(state, "trace_context", None)
            )
            effective_ctx = state_trace_ctx or trace_context_for_state(
                _ACTIVE_TRACE_CONTEXT.get()
            )
            gen_mgr = _ACTIVE_GENERATION_MANAGER.get()
            if gen_mgr is not None:
                effective_ctx = gen_mgr.get_effective_trace_context(
                    state, effective_ctx
                )
            node_meta = _extract_node_trace_metadata(name, state)

            with LangfuseTracer.trace_node(
                name=name,
                as_type=as_type,
                trace_context=effective_ctx,
                input_data=input_summary,
                metadata=node_meta,
            ) as obs:
                try:
                    result = fn(state)
                except Exception as exc:
                    if run_log is not None:
                        run_log.write(
                            "node_error",
                            node=name,
                            input_state=state,
                            error_type=type(exc).__name__,
                            error=str(exc),
                            duration_seconds=time.monotonic() - started_at,
                        )
                    raise
                if run_log is not None:
                    merged_state = _merge_state(state, result)
                    run_log.write(
                        "node_end",
                        node=name,
                        output_delta=result,
                        output_state=merged_state,
                        duration_seconds=time.monotonic() - started_at,
                    )
                    if gen_mgr is not None:
                        gen_mgr.record_node_completion(merged_state)
                if obs is not None and hasattr(obs, "update"):
                    _update_node_observation(obs, name, state, result, node_meta)
                if isinstance(result, dict):
                    # Preserve the iteration trace_context across sibling nodes in the DAG
                    active_ctx = (
                        dict(effective_ctx) if isinstance(effective_ctx, dict) else None
                    ) or trace_context_for_state(_ACTIVE_TRACE_CONTEXT.get())
                    if active_ctx:
                        result["trace_context"] = active_ctx
                return result

        return wrapped

    return decorator
