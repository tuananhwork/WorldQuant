"""Tracing core: _has_active_trace, _mark_observation_error, _activate_observation, sanitize_root_trace_metadata and related definitions."""

from __future__ import annotations

import logging
import os
import socket
from contextlib import contextmanager
from contextvars import ContextVar, Token
from typing import TYPE_CHECKING, Any, Callable, Generator
from urllib.parse import urlparse

from brain_research.config import Settings, load_settings

if TYPE_CHECKING:
    pass
from brain_research.application.tracing_generation import (
    GenerationSpanManager,
    _observation_trace_context,
    keep_under_parent,
)
from brain_research.application.tracing_names import (
    OBS_ITERATION,
    OBS_RUN_SUMMARY,
    TRACE_ITERATION,
    TRACE_RUN_SUMMARY,
)
from brain_research.application.tracing_run_scope import (
    _ACTIVE_RUN_SCOPE,
    DEFAULT_TRACE_TAGS,
    RunTraceScope,
    propagated_metadata,
    split_lane_run_id,
)

logger = logging.getLogger(__name__)


_ACTIVE_TRACE_CONTEXT: ContextVar[Any | None] = ContextVar(
    "worldquant_langfuse_trace_context", default=None
)


_ACTIVE_GENERATION_MANAGER: ContextVar[Any | None] = ContextVar(
    "worldquant_active_generation_manager", default=None
)


def _has_active_trace(client: Any, trace_context: Any | None = None) -> bool:
    """Return whether an SDK or explicitly propagated trace is available."""
    if trace_context is not None or _ACTIVE_TRACE_CONTEXT.get() is not None:
        return True
    if client is None:
        return False
    try:
        # Read the OTel context directly: the SDK's get_current_trace_id() logs a
        # "No active span" error every time it is asked outside a span.
        from opentelemetry import trace as otel_trace

        if otel_trace.get_current_span().get_span_context().is_valid:
            return True
    except Exception:
        logger.debug("Suppressed exception in _has_active_trace()", exc_info=True)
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
    "base_run_id",
    "lane",
    "iteration_id",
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


def _best_effort(label: str, action: Callable[[], Any]) -> None:
    """Run a telemetry cleanup action, logging (never raising) on failure."""
    try:
        action()
    except Exception:
        logger.debug("Suppressed exception in %s()", label, exc_info=True)


def _run_identity(settings: Settings | None) -> tuple[str, str, str, str]:
    """User, release, policy version and environment labels for the root trace."""
    user_id = os.getenv("AUTH_USER") or os.getenv("USER") or "worldquant-agent-worker"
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
    return user_id, release, version, environment


def _open_iteration_observation(
    client: Any,
    run_id: str,
    iteration_id: str,
    metadata: dict[str, Any] | None,
    full_meta: dict[str, Any],
    is_nested: bool,
    scope: RunTraceScope | None,
) -> tuple[Any, Any, Any]:
    """Enter the propagation and observation contexts for an iteration trace.

    Outside an active trace the iteration is the root of its own
    ``worldquant.iteration`` trace, grouped with the rest of the run through the
    run scope's ``session_id``. Returns ``(prop_cm, obs_cm, obs)``; ``obs`` is
    ``None`` when tracing is unavailable or failed to start.
    """
    prop_cm = None
    obs_cm = None
    obs = None
    try:
        if client is not None:
            obs_cm = client.start_as_current_observation(
                trace_context=_ACTIVE_TRACE_CONTEXT.get() if is_nested else None,
                name=OBS_ITERATION,
                as_type="chain",
                input={
                    "run_id": run_id,
                    "iteration_id": iteration_id,
                    **(metadata or {}),
                },
                metadata=full_meta,
            )
            obs = obs_cm.__enter__()
            if is_nested:
                keep_under_parent(obs, _ACTIVE_TRACE_CONTEXT.get())

        if obs is not None and not is_nested:
            from langfuse import propagate_attributes

            identity: dict[str, Any] = {}
            if scope is not None:
                identity = {
                    "user_id": scope.user_id,
                    "version": scope.version,
                    "environment": scope.environment,
                }
            # Entered inside the root span so the SDK applies the attributes to
            # it (and to every child) instead of warning about no active span.
            prop_cm = propagate_attributes(
                trace_name=TRACE_ITERATION,
                session_id=scope.session_id if scope is not None else run_id,
                metadata=propagated_metadata(
                    {**(scope.metadata if scope is not None else {}), **full_meta}
                ),
                tags=list(scope.tags)
                if scope is not None
                else list(DEFAULT_TRACE_TAGS),
                **identity,
            )
            prop_cm.__enter__()
    except Exception:
        obs = None
    return prop_cm, obs_cm, obs


def _host_reachable(host: str, timeout: float = 2.0) -> bool:
    """[GUARD:LANGFUSE_REACHABILITY] TCP-probe the Langfuse host once at client creation.

    A dead host otherwise makes every span-batch export retry and flood the run log.
    """
    parsed = urlparse(host)
    if not parsed.hostname:
        return False
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    try:
        with socket.create_connection((parsed.hostname, port), timeout=timeout):
            return True
    except OSError:
        return False


def _emit_run_summary(client: Any, scope: RunTraceScope) -> None:
    """Publish the run outcome as a short ``worldquant.run_summary`` trace."""
    from langfuse import propagate_attributes

    with client.start_as_current_observation(
        name=OBS_RUN_SUMMARY,
        as_type="chain",
        input={"run_id": scope.run_id, **scope.metadata},
        metadata=scope.metadata,
    ) as obs:
        with propagate_attributes(
            trace_name=TRACE_RUN_SUMMARY,
            session_id=scope.session_id,
            user_id=scope.user_id,
            version=scope.version,
            environment=scope.environment,
            metadata=propagated_metadata(scope.metadata),
            tags=list(scope.tags),
        ):
            update: dict[str, Any] = {
                "output": {"run_id": scope.run_id, **scope.output}
            }
            if scope.level is not None:
                update["level"] = scope.level
            if scope.status_message is not None:
                update["status_message"] = scope.status_message
            obs.update(**update)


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

            if enabled and pub_key and sec_key and not _host_reachable(str(host or "")):
                logger.warning(
                    "Langfuse host %s is unreachable; tracing disabled for this process",
                    host,
                )
                enabled = False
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
    ) -> Generator[RunTraceScope | None, None, None]:
        """Run scope shared by every harvest-cycle trace of an autonomous run.

        No long-lived observation is opened: each iteration becomes its own
        trace in the run's session (``session_id`` is the base run id, so the
        parallel lanes of one run share it), and the run outcome written via
        ``scope.update(output=...)`` is published as a ``worldquant.run_summary``
        trace on exit.
        """
        client = cls.get_client(settings)
        if client is None:
            yield None
            return

        user_id, release, version, environment = _run_identity(settings)
        base_run_id, lane = split_lane_run_id(run_id)
        full_meta = sanitize_root_trace_metadata(
            {
                "run_id": run_id,
                "base_run_id": base_run_id,
                "lane": lane,
                "version": version,
                "release": release,
                "environment": environment,
                **(metadata or {}),
            }
        )
        scope_tags = list(tags or DEFAULT_TRACE_TAGS)
        if lane is not None:
            scope_tags.append(f"lane:{lane}")
        scope = RunTraceScope(
            run_id=run_id,
            session_id=base_run_id,
            user_id=user_id,
            version=version,
            environment=environment,
            tags=scope_tags,
            metadata=full_meta,
            lane=lane,
        )
        token = _ACTIVE_RUN_SCOPE.set(scope)
        try:
            yield scope
        except Exception as exc:
            scope.update(level="ERROR", status_message=str(exc))
            raise
        finally:
            _best_effort("trace_run", lambda: _ACTIVE_RUN_SCOPE.reset(token))
            _best_effort("trace_run", lambda: _emit_run_summary(client, scope))
            _best_effort("trace_run", lambda: client.flush())

    @classmethod
    @contextmanager
    def trace_iteration(
        cls,
        run_id: str,
        iteration_id: str,
        metadata: dict[str, Any] | None = None,
        settings: Settings | None = None,
    ) -> Generator[Any, None, None]:
        """Trace for one autonomous research iteration (harvest cycle).

        Outside an active trace it is the root of its own trace, in the session
        of the enclosing ``trace_run`` scope. Inside an active trace it nests as
        a child chain span.
        """
        import uuid

        from brain_research.application.run_logging import (
            RunLog,
            activate_run_log,
            reset_run_log,
        )

        client = cls.get_client(settings)
        scope = _ACTIVE_RUN_SCOPE.get()
        full_meta: dict[str, Any] = {
            "run_id": run_id,
            "iteration_id": iteration_id,
            **(metadata or {}),
        }
        if scope is not None and scope.lane is not None:
            full_meta.setdefault("lane", scope.lane)

        is_nested = _has_active_trace(client)
        exit_info: tuple[Any, Any, Any] = (None, None, None)
        prop_cm, obs_cm, obs = _open_iteration_observation(
            client, run_id, iteration_id, metadata, full_meta, is_nested, scope
        )
        trace_id = str(getattr(obs, "trace_id", None) or uuid.uuid4().hex)
        run_log = RunLog(trace_id, run_id, iteration_id)
        run_log_token = activate_run_log(run_log)
        run_log.write(
            "iteration_context", metadata=full_meta, langfuse_enabled=client is not None
        )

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
                _best_effort("trace_iteration", lambda: gen_mgr.close_active())
            if gen_token is not None:
                _best_effort(
                    "trace_iteration",
                    lambda: _ACTIVE_GENERATION_MANAGER.reset(gen_token),
                )
            run_log.write(
                "iteration_end",
                status="ERROR" if exit_info[1] is not None else "COMPLETED",
            )
            reset_run_log(run_log_token)
            if prop_cm is not None:
                _best_effort("trace_iteration", lambda: prop_cm.__exit__(*exit_info))
            if obs_cm is not None:
                _best_effort("trace_iteration", lambda: obs_cm.__exit__(*exit_info))
            if client is not None and not is_nested:
                _best_effort("trace_iteration", lambda: client.flush())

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
        effective_context = trace_context or _ACTIVE_TRACE_CONTEXT.get()
        try:
            obs_cm = client.start_as_current_observation(
                trace_context=effective_context,
                name=name,
                as_type=as_type,
                input=input_data,
                metadata=metadata or {},
            )
            obs = obs_cm.__enter__()
            keep_under_parent(obs, effective_context)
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

        effective_context = _ACTIVE_TRACE_CONTEXT.get()
        try:
            obs_cm = client.start_as_current_observation(
                trace_context=effective_context,
                name=name,
                as_type="generation",
                model=model,
                input=input_messages,
                metadata=metadata or {},
            )
            obs = obs_cm.__enter__()
            keep_under_parent(obs, effective_context)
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

        effective_context = trace_context or _ACTIVE_TRACE_CONTEXT.get()
        try:
            obs_cm = client.start_as_current_observation(
                trace_context=effective_context,
                name=name,
                as_type="span",
                input=input_data,
                metadata=metadata or {},
            )
            obs = obs_cm.__enter__()
            keep_under_parent(obs, effective_context)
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
        comment: str | None = None,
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
        if comment:
            score_kwargs["comment"] = comment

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
