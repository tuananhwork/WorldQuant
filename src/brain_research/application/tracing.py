"""Langfuse observability integration for WorldQuant Brain research workflow."""

from __future__ import annotations

import os
from contextlib import contextmanager
from contextvars import ContextVar, Token
from typing import Any, Callable, Generator

from brain_research.config import Settings, load_settings
from brain_research.graph.state import GraphState

_ACTIVE_TRACE_CONTEXT: ContextVar[Any | None] = ContextVar(
    "worldquant_langfuse_trace_context", default=None
)


def _observation_trace_context(observation: Any) -> Any | None:
    """Build an explicit SDK context for propagation across graph boundaries."""
    if isinstance(observation, dict):
        trace_id = observation.get("trace_id")
        observation_id = observation.get("parent_span_id")
    else:
        trace_id = getattr(observation, "trace_id", None)
        observation_id = getattr(observation, "id", None)
    if not trace_id or not observation_id:
        return None
    try:
        from langfuse.types import TraceContext

        return TraceContext(trace_id=str(trace_id), parent_span_id=str(observation_id))
    except Exception:
        return None


def trace_context_for_state(observation: Any) -> dict[str, str] | None:
    """Return the serializable trace context carried through LangGraph state."""
    context = _observation_trace_context(observation)
    if context is None:
        return None
    if isinstance(context, dict):
        return {
            "trace_id": str(context.get("trace_id", "")),
            "parent_span_id": str(context.get("parent_span_id", "")),
        }
    return {
        "trace_id": str(getattr(context, "trace_id", "")),
        "parent_span_id": str(
            getattr(context, "parent_span_id", getattr(context, "id", ""))
        ),
    }


@contextmanager
def _activate_observation(observation: Any) -> Generator[None, None, None]:
    token: Token[Any | None] | None = None
    context = _observation_trace_context(observation)
    if context is not None:
        token = _ACTIVE_TRACE_CONTEXT.set(context)
    try:
        yield
    finally:
        if token is not None:
            _ACTIVE_TRACE_CONTEXT.reset(token)


class LangfuseTracer:
    """Manages Langfuse client and provides structured tracing context managers."""

    _client: Any = None
    _initialized: bool = False

    @classmethod
    def get_client(cls, settings: Settings | None = None) -> Any:
        if cls._initialized:
            return cls._client

        cls._initialized = True
        try:
            cfg = settings or load_settings()
            env_flag = os.getenv("LANGFUSE_ENABLED", "false").lower()
            enabled = bool(
                getattr(cfg, "langfuse_enabled", False)
                or env_flag in ("true", "1", "yes")
            )
            pub_key = getattr(cfg, "langfuse_public_key", None) or os.getenv(
                "LANGFUSE_PUBLIC_KEY"
            )
            sec_key = (
                cfg.langfuse_secret_key.get_secret_value()
                if cfg.langfuse_secret_key
                else None
            ) or os.getenv("LANGFUSE_SECRET_KEY")
            host = getattr(cfg, "langfuse_host", None) or os.getenv(
                "LANGFUSE_HOST", "http://127.0.0.1:3000"
            )

            if enabled and pub_key and sec_key:
                from langfuse import Langfuse

                cls._client = Langfuse(
                    public_key=pub_key,
                    secret_key=sec_key,
                    host=host,
                )
            else:
                cls._client = None
        except Exception:
            cls._client = None

        return cls._client

    @classmethod
    def reset(cls) -> None:
        cls._client = None
        cls._initialized = False

    @classmethod
    @contextmanager
    def trace_run(
        cls,
        run_id: str,
        metadata: dict[str, Any] | None = None,
        tags: list[str] | None = None,
        settings: Settings | None = None,
    ) -> Generator[Any, None, None]:
        """Root trace for an entire multi-iteration autonomous research run."""
        client = cls.get_client(settings)
        if client is None:
            yield None
            return

        full_meta = {
            "run_id": run_id,
            **(metadata or {}),
        }
        prop_cm = None
        obs_cm = None
        obs = None
        try:
            from langfuse import propagate_attributes

            prop_cm = propagate_attributes(
                trace_name="worldquant:autonomous_run",
                session_id=run_id,
                metadata=full_meta,
                tags=tags or ["worldquant", "langgraph", "alpha-research"],
            )
            prop_cm.__enter__()

            obs_cm = client.start_as_current_observation(
                name="worldquant:autonomous_run",
                as_type="chain",
                input={"run_id": run_id, **(metadata or {})},
                metadata=full_meta,
            )
            obs = obs_cm.__enter__()
        except Exception:
            obs = None

        try:
            with _activate_observation(obs):
                yield obs
        finally:
            if obs_cm is not None:
                try:
                    obs_cm.__exit__(None, None, None)
                except Exception:
                    pass
            if prop_cm is not None:
                try:
                    prop_cm.__exit__(None, None, None)
                except Exception:
                    pass
            try:
                client.flush()
            except Exception:
                pass

    @classmethod
    @contextmanager
    def trace_iteration(
        cls,
        run_id: str,
        iteration_id: str,
        metadata: dict[str, Any] | None = None,
        settings: Settings | None = None,
    ) -> Generator[Any, None, None]:
        """Trace observation for one autonomous research iteration.

        When called inside an active trace_run, nests as a child chain span.
        When called standalone, establishes the root trace for the iteration.
        """
        client = cls.get_client(settings)
        if client is None:
            yield None
            return

        full_meta = {
            "run_id": run_id,
            "iteration_id": iteration_id,
            **(metadata or {}),
        }

        is_nested = False
        try:
            is_nested = client.get_current_trace_id() is not None
        except Exception:
            is_nested = False

        prop_cm = None
        obs_cm = None
        obs = None
        try:
            if not is_nested:
                from langfuse import propagate_attributes

                prop_cm = propagate_attributes(
                    trace_name="worldquant:autonomous_iteration",
                    session_id=run_id,
                    metadata=full_meta,
                    tags=["worldquant", "langgraph", "alpha-research"],
                )
                prop_cm.__enter__()

            obs_name = (
                f"worldquant:{iteration_id}"
                if is_nested
                else "worldquant:autonomous_iteration"
            )
            obs_cm = client.start_as_current_observation(
                name=obs_name,
                as_type="chain",
                input={
                    "run_id": run_id,
                    "iteration_id": iteration_id,
                    **(metadata or {}),
                },
                metadata=full_meta,
            )
            obs = obs_cm.__enter__()
        except Exception:
            obs = None

        try:
            with _activate_observation(obs):
                yield obs
        finally:
            if obs_cm is not None:
                try:
                    obs_cm.__exit__(None, None, None)
                except Exception:
                    pass
            if prop_cm is not None:
                try:
                    prop_cm.__exit__(None, None, None)
                except Exception:
                    pass
            if not is_nested:
                try:
                    client.flush()
                except Exception:
                    pass

    @classmethod
    @contextmanager
    def trace_node(
        cls,
        name: str,
        as_type: str = "span",
        input_data: Any = None,
        metadata: dict[str, Any] | None = None,
        require_active_trace: bool = True,
        trace_context: Any | None = None,
    ) -> Generator[Any, None, None]:
        """Span for an individual node or subagent in the LangGraph pipeline.

        By default require_active_trace=True prevents creating fragmented,
        orphaned single-node root traces when graph is invoked without an iteration/run.
        """
        client = cls.get_client()
        if client is None:
            yield None
            return

        if require_active_trace:
            has_active = False
            try:
                has_active = client.get_current_trace_id() is not None
            except Exception:
                has_active = False
            if not has_active:
                yield None
                return

        obs_cm = None
        obs = None
        try:
            obs_cm = client.start_as_current_observation(
                trace_context=trace_context or _ACTIVE_TRACE_CONTEXT.get(),
                name=name,
                as_type=as_type,
                input=input_data,
                metadata=metadata or {},
            )
            obs = obs_cm.__enter__()
        except Exception:
            obs = None

        try:
            with _activate_observation(obs):
                yield obs
        finally:
            if obs_cm is not None:
                try:
                    obs_cm.__exit__(None, None, None)
                except Exception:
                    pass

    @classmethod
    @contextmanager
    def trace_generation(
        cls,
        name: str,
        model: str,
        input_messages: Any,
        metadata: dict[str, Any] | None = None,
    ) -> Generator[Any, None, None]:
        """Observation for LLM structured output generation.

        Nests under the current active observation without mutating trace name/metadata.
        """
        client = cls.get_client()
        if client is None:
            yield None
            return

        obs_cm = None
        obs = None
        try:
            obs_cm = client.start_as_current_observation(
                trace_context=_ACTIVE_TRACE_CONTEXT.get(),
                name=name,
                as_type="generation",
                model=model,
                input=input_messages,
                metadata=metadata or {},
            )
            obs = obs_cm.__enter__()
        except Exception:
            obs = None

        try:
            with _activate_observation(obs):
                yield obs
        finally:
            if obs_cm is not None:
                try:
                    obs_cm.__exit__(None, None, None)
                except Exception:
                    pass

    @classmethod
    def record_score(
        cls,
        name: str,
        value: float | str,
        data_type: str = "NUMERIC",
        metadata: dict[str, Any] | None = None,
    ) -> None:
        """Record an evaluation metric/score on the active trace."""
        client = cls.get_client()
        if client is None:
            return
        try:
            trace_id = client.get_current_trace_id()
            if trace_id:
                client.create_score(
                    trace_id=trace_id,
                    name=name,
                    value=value,
                    data_type=data_type,
                    metadata=metadata,
                )
        except Exception:
            pass

    @classmethod
    def flush(cls) -> None:
        client = cls.get_client()
        if client is not None:
            try:
                client.flush()
            except Exception:
                pass


def traced_graph_node(
    name: str,
    as_type: str = "span",
) -> Callable[[Callable[[GraphState], GraphState]], Callable[[GraphState], GraphState]]:
    """Decorator to wrap a LangGraph node function in a Langfuse observation."""

    def decorator(
        fn: Callable[[GraphState], GraphState],
    ) -> Callable[[GraphState], GraphState]:
        def wrapped(state: GraphState) -> GraphState:
            with LangfuseTracer.trace_node(
                name=name,
                as_type=as_type,
                trace_context=state.get("trace_context"),
                input_data={
                    "status": state.get("status"),
                    "iteration_id": state.get("iteration_id"),
                },
            ) as obs:
                try:
                    result = fn(state)
                except Exception as exc:
                    if obs is not None and hasattr(obs, "update"):
                        try:
                            obs.update(
                                level="ERROR",
                                status_message=str(exc),
                                output={"error": str(exc), "status": "ERROR"},
                            )
                        except Exception:
                            pass
                    raise

                if obs is not None and hasattr(obs, "update"):
                    try:
                        output_summary: dict[str, Any] = {
                            "status": result.get("status"),
                        }
                        if name == "research_agent" and result.get("research_packet"):
                            output_summary["source_count"] = len(
                                result["research_packet"].get("source_manifest", [])
                            )
                        elif name == "expression_agent" and result.get("candidate"):
                            output_summary["candidate_id"] = result["candidate"].get(
                                "candidate_id"
                            )
                            output_summary["expression"] = result["candidate"].get(
                                "expression"
                            )
                        elif name == "evaluate" and result.get("evaluation"):
                            eval_res = result["evaluation"]
                            output_summary["verdict"] = eval_res.get("verdict")
                            output_summary["sharpe"] = eval_res.get("sharpe")
                            output_summary["fitness"] = eval_res.get("fitness")
                            # Record scores to Langfuse trace
                            if eval_res.get("sharpe") is not None:
                                LangfuseTracer.record_score(
                                    "sharpe_ratio",
                                    float(eval_res["sharpe"]),
                                    data_type="NUMERIC",
                                )
                            if eval_res.get("fitness") is not None:
                                LangfuseTracer.record_score(
                                    "fitness",
                                    float(eval_res["fitness"]),
                                    data_type="NUMERIC",
                                )
                            if eval_res.get("verdict"):
                                LangfuseTracer.record_score(
                                    "evaluation_verdict",
                                    str(eval_res["verdict"]),
                                    data_type="CATEGORICAL",
                                )
                        obs.update(output=output_summary)
                    except Exception:
                        pass
                return result

        return wrapped

    return decorator
