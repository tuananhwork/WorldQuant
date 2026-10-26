"""Langfuse observability integration for WorldQuant Brain research workflow."""

from __future__ import annotations

import logging
import os
from contextlib import contextmanager
from contextvars import ContextVar, Token
from typing import TYPE_CHECKING, Any, Callable, Generator

from brain_research.application.tracing_summaries import (
    _extract_node_input_summary,
    _extract_node_output_summary,
    _extract_node_trace_metadata,
    _safe_dict,
    _safe_get,
)
from brain_research.config import Settings, load_settings

logger = logging.getLogger(__name__)


if TYPE_CHECKING:
    from brain_research.graph.state import GraphState

_ACTIVE_TRACE_CONTEXT: ContextVar[Any | None] = ContextVar(
    "worldquant_langfuse_trace_context", default=None
)
_ACTIVE_GENERATION_MANAGER: ContextVar[Any | None] = ContextVar(
    "worldquant_active_generation_manager", default=None
)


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


def with_trace_context(
    fn: Callable[..., Any],
    trace_context: Any | None = None,
) -> Callable[..., Any]:
    """Wrap a callable to execute within active trace context across thread boundaries."""
    ctx_to_use = trace_context or get_active_trace_context()

    def wrapped(*args: Any, **kwargs: Any) -> Any:
        with set_active_trace_context(ctx_to_use):
            return fn(*args, **kwargs)

    return wrapped


def run_with_trace_context(
    fn: Callable[..., Any],
    trace_context: Any | None,
    *args: Any,
    **kwargs: Any,
) -> Any:
    """Execute fn with trace_context explicitly set in ContextVar for worker threads."""
    with set_active_trace_context(trace_context):
        return fn(*args, **kwargs)


def _has_active_trace(client: Any, trace_context: Any | None = None) -> bool:
    """Return whether an SDK or explicitly propagated trace is available."""
    if trace_context is not None or _ACTIVE_TRACE_CONTEXT.get() is not None:
        return True
    try:
        return client.get_current_trace_id() is not None
    except Exception:
        return False


def _mark_observation_error(
    observation: Any,
    exc: BaseException,
    extra_output: dict[str, Any] | None = None,
) -> None:
    """Best-effort error finalization shared by every tracing context manager."""
    if observation is None or not hasattr(observation, "update"):
        return
    try:
        output = {"status": "ERROR", "error": str(exc)}
        if extra_output:
            output.update(extra_output)
        observation.update(
            level="ERROR",
            status_message=str(exc),
            output=output,
        )
    except Exception:
        logger.debug("Suppressed exception in _mark_observation_error()", exc_info=True)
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
            try:
                _ACTIVE_TRACE_CONTEXT.reset(token)
            except Exception:
                logger.debug(
                    "Suppressed exception in _activate_observation()", exc_info=True
                )
                pass


ALLOWED_ROOT_METADATA_KEYS: set[str] = {
    "run_id",
    "version",
    "release",
    "environment",
    "requested_iterations",
    "iteration_limit",
    "research_loop_enabled",
    "wqb_adapter_mode",
    "source_uris",
    "category",
    "topic",
    "total_simulations",
    "total_candidates",
    "run_verdict",
    "status",
    "execution_mode",
    "user_id",
    "session_id",
    "resourceAttributes",
    "scope",
}


def sanitize_root_trace_metadata(metadata: dict[str, Any] | None) -> dict[str, Any]:
    """ADR-198: Strip leaf-level candidate, optimizer, and node attributes from root trace metadata."""
    if not metadata or not isinstance(metadata, dict):
        return {}
    return {k: v for k, v in metadata.items() if k in ALLOWED_ROOT_METADATA_KEYS}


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
            if settings is not None:
                cfg = settings
                enabled = bool(getattr(cfg, "langfuse_enabled", False))
            else:
                cfg = load_settings()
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
            environment = (
                getattr(cfg, "environment", None)
                or os.getenv("LANGFUSE_ENVIRONMENT")
                or os.getenv("ENVIRONMENT")
                or "local"
            )

            if enabled and pub_key and sec_key:
                from langfuse import Langfuse

                release = os.getenv("LANGFUSE_RELEASE") or os.getenv("APP_RELEASE")
                if not release:
                    try:
                        import subprocess

                        release = subprocess.check_output(
                            ["git", "rev-parse", "--short", "HEAD"],
                            stderr=subprocess.DEVNULL,
                            text=True,
                        ).strip()
                    except Exception:
                        release = "2026.1"

                cls._client = Langfuse(
                    public_key=pub_key,
                    secret_key=sec_key,
                    host=host,
                    release=release,
                    environment=environment,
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

        user_id = (
            os.getenv("AUTH_USER") or os.getenv("USER") or "worldquant-agent-worker"
        )
        release = os.getenv("APP_RELEASE")
        if not release:
            try:
                import subprocess

                release = subprocess.check_output(
                    ["git", "rev-parse", "--short", "HEAD"],
                    stderr=subprocess.DEVNULL,
                    text=True,
                ).strip()
            except Exception:
                release = "2026.1"
        version = (
            getattr(settings, "policy_version", None)
            or os.getenv("POLICY_VERSION")
            or "runtime-2026-09-07"
        )
        environment = (
            getattr(settings, "environment", None)
            or os.getenv("LANGFUSE_ENVIRONMENT")
            or os.getenv("ENVIRONMENT")
            or "local"
        )

        full_meta = sanitize_root_trace_metadata(
            {
                "run_id": run_id,
                "version": version,
                "release": release,
                "environment": environment,
                **(metadata or {}),
            }
        )
        prop_cm = None
        obs_cm = None
        obs = None
        exit_info: tuple[Any, Any, Any] = (None, None, None)
        try:
            from langfuse import propagate_attributes

            prop_cm = propagate_attributes(
                trace_name="worldquant:autonomous_run",
                session_id=run_id,
                user_id=user_id,
                version=version,
                environment=environment,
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
                if obs is not None and hasattr(obs, "update"):
                    try:
                        obs.update(output={"run_id": run_id, "status": "RUNNING"})
                        if client is not None and hasattr(client, "flush"):
                            client.flush()
                    except Exception:
                        logger.debug(
                            "Suppressed exception in trace_run()", exc_info=True
                        )
                        pass
                yield obs
        except Exception as exc:
            exit_info = (type(exc), exc, exc.__traceback__)
            _mark_observation_error(obs, exc)
            raise
        finally:
            if obs_cm is not None:
                try:
                    obs_cm.__exit__(*exit_info)
                except Exception:
                    logger.debug("Suppressed exception in trace_run()", exc_info=True)
                    pass
            if prop_cm is not None:
                try:
                    prop_cm.__exit__(*exit_info)
                except Exception:
                    logger.debug("Suppressed exception in trace_run()", exc_info=True)
                    pass
            try:
                client.flush()
            except Exception:
                logger.debug("Suppressed exception in trace_run()", exc_info=True)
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
        import uuid

        from brain_research.application.run_logging import (
            RunLog,
            activate_run_log,
            reset_run_log,
        )

        client = cls.get_client(settings)
        full_meta = {
            "run_id": run_id,
            "iteration_id": iteration_id,
            **(metadata or {}),
        }

        is_nested = _has_active_trace(client)
        trace_id = None
        if client is not None:
            try:
                trace_id = client.get_current_trace_id()
            except Exception:
                trace_id = None
        trace_id = str(trace_id or uuid.uuid4().hex)
        run_log = RunLog(trace_id, run_id, iteration_id)
        run_log_token = activate_run_log(run_log)
        run_log.write(
            "iteration_context", metadata=full_meta, langfuse_enabled=client is not None
        )

        prop_cm = None
        obs_cm = None
        obs = None
        exit_info: tuple[Any, Any, Any] = (None, None, None)
        try:
            if client is not None and not is_nested:
                from langfuse import propagate_attributes

                prop_cm = propagate_attributes(
                    trace_name="worldquant:autonomous_iteration",
                    session_id=run_id,
                    metadata=full_meta,
                    tags=["worldquant", "langgraph", "alpha-research"],
                )
                prop_cm.__enter__()

            if client is not None:
                obs_name = (
                    f"worldquant:{iteration_id}"
                    if is_nested
                    else "worldquant:autonomous_iteration"
                )
                obs_cm = client.start_as_current_observation(
                    trace_context=_ACTIVE_TRACE_CONTEXT.get() if is_nested else None,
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

        gen_mgr = (
            GenerationSpanManager(client, obs)
            if (client is not None and obs is not None)
            else None
        )
        gen_token = (
            _ACTIVE_GENERATION_MANAGER.set(gen_mgr) if gen_mgr is not None else None
        )
        try:
            with _activate_observation(obs):
                if obs is not None and hasattr(obs, "update"):
                    try:
                        obs.update(
                            output={
                                "run_id": run_id,
                                "iteration_id": iteration_id,
                                "status": "RUNNING",
                            }
                        )
                        if client is not None and hasattr(client, "flush"):
                            client.flush()
                    except Exception:
                        logger.debug(
                            "Suppressed exception in trace_iteration()", exc_info=True
                        )
                        pass
                yield obs
        except Exception as exc:
            exit_info = (type(exc), exc, exc.__traceback__)
            run_log.write(
                "iteration_error", error_type=type(exc).__name__, error=str(exc)
            )
            _mark_observation_error(obs, exc)
            raise
        finally:
            if gen_mgr is not None:
                try:
                    gen_mgr.close_active()
                except Exception:
                    logger.debug(
                        "Suppressed exception in trace_iteration()", exc_info=True
                    )
                    pass
            if gen_token is not None:
                try:
                    _ACTIVE_GENERATION_MANAGER.reset(gen_token)
                except Exception:
                    logger.debug(
                        "Suppressed exception in trace_iteration()", exc_info=True
                    )
                    pass
            run_log.write(
                "iteration_end",
                status="ERROR" if exit_info[1] is not None else "COMPLETED",
            )
            reset_run_log(run_log_token)
            if obs_cm is not None:
                try:
                    obs_cm.__exit__(*exit_info)
                except Exception:
                    logger.debug(
                        "Suppressed exception in trace_iteration()", exc_info=True
                    )
                    pass
            if prop_cm is not None:
                try:
                    prop_cm.__exit__(*exit_info)
                except Exception:
                    logger.debug(
                        "Suppressed exception in trace_iteration()", exc_info=True
                    )
                    pass
            if client is not None and not is_nested:
                try:
                    client.flush()
                except Exception:
                    logger.debug(
                        "Suppressed exception in trace_iteration()", exc_info=True
                    )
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

        if require_active_trace and not _has_active_trace(client, trace_context):
            yield None
            return

        obs_cm = None
        obs = None
        exit_info: tuple[Any, Any, Any] = (None, None, None)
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
        except Exception as exc:
            exit_info = (type(exc), exc, exc.__traceback__)
            _mark_observation_error(obs, exc)
            raise
        finally:
            if obs_cm is not None:
                try:
                    obs_cm.__exit__(*exit_info)
                except Exception:
                    logger.debug("Suppressed exception in trace_node()", exc_info=True)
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
        exit_info: tuple[Any, Any, Any] = (None, None, None)
        if not _has_active_trace(client):
            yield None
            return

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
        except Exception as exc:
            exit_info = (type(exc), exc, exc.__traceback__)
            _mark_observation_error(obs, exc)
            raise
        finally:
            if obs_cm is not None:
                try:
                    obs_cm.__exit__(*exit_info)
                except Exception:
                    logger.debug(
                        "Suppressed exception in trace_generation()", exc_info=True
                    )
                    pass

    @classmethod
    @contextmanager
    def trace_span(
        cls,
        name: str,
        input_data: Any = None,
        metadata: dict[str, Any] | None = None,
        error_output: Callable[[BaseException], dict[str, Any]] | None = None,
        trace_context: Any | None = None,
    ) -> Generator[Any, None, None]:
        """Span for fine-grained internal operations (e.g., fetch_source, ast_validation, dedupe_check)."""
        client = cls.get_client()
        if client is None:
            yield None
            return

        obs_cm = None
        obs = None
        exit_info: tuple[Any, Any, Any] = (None, None, None)
        if not _has_active_trace(client, trace_context):
            yield None
            return

        try:
            obs_cm = client.start_as_current_observation(
                trace_context=trace_context or _ACTIVE_TRACE_CONTEXT.get(),
                name=name,
                as_type="span",
                input=input_data,
                metadata=metadata or {},
            )
            obs = obs_cm.__enter__()
        except Exception:
            obs = None

        try:
            with _activate_observation(obs):
                yield obs
        except Exception as exc:
            exit_info = (type(exc), exc, exc.__traceback__)
            extra_output = None
            if error_output is not None:
                try:
                    extra_output = error_output(exc)
                except Exception:
                    extra_output = None
            _mark_observation_error(obs, exc, extra_output=extra_output)
            raise
        finally:
            if obs_cm is not None:
                try:
                    obs_cm.__exit__(*exit_info)
                except Exception:
                    logger.debug("Suppressed exception in trace_span()", exc_info=True)
                    pass

    @classmethod
    def record_score(
        cls,
        name: str,
        value: float | str | bool,
        data_type: str = "NUMERIC",
        metadata: dict[str, Any] | None = None,
        trace_id: str | None = None,
        observation_id: str | None = None,
    ) -> None:
        """Record an evaluation metric/score on the active trace with multi-tier trace_id resolution."""
        client = cls.get_client()
        if client is None:
            return

        # Multi-tier trace_id resolution
        target_trace_id = trace_id or None
        if not target_trace_id:
            try:
                target_trace_id = client.get_current_trace_id()
            except Exception:
                target_trace_id = None

        if not target_trace_id:
            ctx = _ACTIVE_TRACE_CONTEXT.get()
            if isinstance(ctx, dict):
                target_trace_id = ctx.get("trace_id")
            elif ctx is not None:
                target_trace_id = getattr(ctx, "trace_id", None)

        if not target_trace_id:
            return

        score_kwargs: dict[str, Any] = {
            "trace_id": str(target_trace_id),
            "name": name,
            "value": value,
            "data_type": data_type,
            "metadata": metadata,
        }
        if observation_id:
            score_kwargs["observation_id"] = str(observation_id)

        try:
            client.create_score(**score_kwargs)
        except Exception:
            logger.debug("Suppressed exception in record_score()", exc_info=True)
            pass

    @classmethod
    def flush(cls) -> None:
        client = cls.get_client()
        if client is not None:
            try:
                client.flush()
            except Exception:
                logger.debug("Suppressed exception in flush()", exc_info=True)
                pass


def traced_graph_route(
    name: str,
    fn: Callable[..., str],
) -> Callable[..., str]:
    """Trace a LangGraph conditional-edge decision with bounded lineage data."""

    global GraphState
    from brain_research.graph.state import GraphState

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
        gen_name = f"generation-{num_part}"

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
                    self.active_obs.update(output=out_summary)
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
            active_ctx_var = _ACTIVE_TRACE_CONTEXT.get()
            effective_ctx = state_trace_ctx or trace_context_for_state(active_ctx_var)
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
                    merged_state = (
                        {**state, **result}
                        if isinstance(state, dict) and isinstance(result, dict)
                        else result
                    )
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
                    try:
                        merged_result: GraphState = (
                            {**state, **result}
                            if isinstance(state, dict) and isinstance(result, dict)
                            else result
                        )

                        # ``_with_event`` creates a terminal summary before a
                        # node applies its final status/candidate delta. Refresh
                        # it from the merged state so the span does not report
                        # the pre-terminal candidate disposition.
                        if isinstance(result, dict) and result.get("terminal_summary"):
                            try:
                                from brain_research.graph.state import (
                                    GraphStateModel,
                                    make_terminal_summary,
                                )

                                summary = _safe_dict(result, "terminal_summary")
                                merged_model = GraphStateModel.from_state(merged_result)
                                result["terminal_summary"] = make_terminal_summary(
                                    merged_model,
                                    terminal_gate=str(
                                        summary.get("terminal_gate") or name
                                    ),
                                    terminal_reason=str(
                                        summary.get("terminal_reason") or "TERMINAL"
                                    ),
                                    candidate_disposition=summary.get(
                                        "candidate_disposition"
                                    ),
                                    decision=summary.get("decision"),
                                    field_gate_status=summary.get("field_gate_status"),
                                    simulation_status=summary.get("simulation_status"),
                                    evaluation_status=summary.get("evaluation_status"),
                                    metrics_completeness=str(
                                        summary.get("metrics_completeness") or "unknown"
                                    ),
                                    submission_status=summary.get("submission_status"),
                                ).model_dump(mode="json")
                                merged_result["terminal_summary"] = result[
                                    "terminal_summary"
                                ]
                            except Exception:
                                logger.debug(
                                    "Suppressed exception in wrapped()", exc_info=True
                                )
                                pass

                        output_summary = _extract_node_output_summary(
                            name, merged_result
                        )

                        if name == "evaluate" and not merged_result.get(
                            "batch_summary"
                        ):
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

                            obs_id = (
                                getattr(obs, "id", None) if obs is not None else None
                            )

                            sharpe = output_summary.get("sharpe")
                            fitness = output_summary.get("fitness")
                            turnover = output_summary.get("turnover")
                            verdict = output_summary.get("verdict")
                            passed = output_summary.get("passed")
                            max_drawdown = output_summary.get("max_drawdown")
                            margin = output_summary.get("margin")

                            if sharpe is not None:
                                LangfuseTracer.record_score(
                                    name="sharpe_ratio",
                                    value=float(sharpe),
                                    data_type="NUMERIC",
                                    trace_id=target_trace_id,
                                    observation_id=obs_id,
                                )
                            if fitness is not None:
                                LangfuseTracer.record_score(
                                    name="fitness",
                                    value=float(fitness),
                                    data_type="NUMERIC",
                                    trace_id=target_trace_id,
                                    observation_id=obs_id,
                                )
                            if turnover is not None:
                                LangfuseTracer.record_score(
                                    name="turnover",
                                    value=float(turnover),
                                    data_type="NUMERIC",
                                    trace_id=target_trace_id,
                                    observation_id=obs_id,
                                )
                            if max_drawdown is not None:
                                LangfuseTracer.record_score(
                                    name="max_drawdown",
                                    value=float(max_drawdown),
                                    data_type="NUMERIC",
                                    trace_id=target_trace_id,
                                    observation_id=obs_id,
                                )
                            if margin is not None:
                                LangfuseTracer.record_score(
                                    name="margin",
                                    value=float(margin),
                                    data_type="NUMERIC",
                                    trace_id=target_trace_id,
                                    observation_id=obs_id,
                                )
                            if verdict is not None:
                                LangfuseTracer.record_score(
                                    name="evaluation_verdict",
                                    value=str(verdict),
                                    data_type="CATEGORICAL",
                                    trace_id=target_trace_id,
                                    observation_id=obs_id,
                                )
                            if passed is not None:
                                LangfuseTracer.record_score(
                                    name="evaluation_passed",
                                    value=bool(passed),
                                    data_type="BOOLEAN",
                                    trace_id=target_trace_id,
                                    observation_id=obs_id,
                                )

                            # Searchable quantitative tags
                            cand_obj = _safe_dict(
                                merged_result, "candidate"
                            ) or _safe_dict(state, "candidate")
                            eval_obj = _safe_dict(
                                merged_result, "evaluation"
                            ) or _safe_dict(state, "evaluation")
                            sim_obj = _safe_dict(
                                merged_result, "simulation"
                            ) or _safe_dict(state, "simulation")
                            alpha_id = (
                                _safe_get(cand_obj, "alpha_id")
                                or _safe_get(sim_obj, "alpha_id")
                                or _safe_get(eval_obj, "alpha_id")
                                or _safe_get(cand_obj, "candidate_id")
                            )

                            tags = []
                            if passed is True:
                                tags.append("PASSED")
                            elif passed is False:
                                tags.append("REJECTED")
                            if sharpe is not None:
                                try:
                                    tags.append(f"sharpe:{float(sharpe):.2f}")
                                except Exception:
                                    tags.append(f"sharpe:{sharpe}")
                            if alpha_id:
                                tags.append(f"alpha:{alpha_id}")

                            if tags:
                                output_summary["tags"] = tags
                                node_meta["tags"] = tags

                        obs.update(output=output_summary, metadata=node_meta)
                    except Exception:
                        logger.debug("Suppressed exception in wrapped()", exc_info=True)
                        pass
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
