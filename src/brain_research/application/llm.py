"""OpenAI-compatible structured-output client."""

from __future__ import annotations

import logging
import os
import random
import time
from pathlib import Path
from typing import Any

import httpx

from brain_research.application.llm_json_completion import (
    LLMContractError,
    ModelT,
    _JsonCompletion,
)
from brain_research.application.tracing import compute_model_cost
from brain_research.application.tracing_core import LangfuseTracer
from brain_research.config import Settings
from brain_research.llm_contracts.base import StepResult

logger = logging.getLogger(__name__)

__all__ = [
    "LLMContractError",
    "OpenAICompatibleClient",
    "compute_llm_exponential_backoff",
]


class OpenAICompatibleClient:
    """Small provider-neutral client for the local ``cli-proxy-api``."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._resolved_model_name: str | None = None
        self._last_usage: dict[str, float] = {}
        self._total_usage: dict[str, float] = {}
        self._client = httpx.Client(
            base_url=settings.llm_base_url.rstrip("/"),
            timeout=httpx.Timeout(
                settings.llm_timeout_seconds,
                connect=settings.llm_connect_timeout_seconds,
            ),
            headers=self._headers(),
        )

    def _headers(self) -> dict[str, str]:
        headers = {"Accept": "application/json", "Content-Type": "application/json"}
        api_key = self._resolve_api_key()
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
        return headers

    def _resolve_api_key(self) -> str | None:
        if self.settings.llm_api_key is not None:
            return self.settings.llm_api_key.get_secret_value()
        candidates = (
            self.settings.llm_api_key_file,
            Path.home() / ".config/cli-proxy-api/config.yaml",
        )
        for path in candidates:
            if path is None or not path.is_file():
                continue
            key = _first_cli_proxy_api_key(path)
            if key:
                return key
        return None

    def models(self) -> list[str]:
        response = self._client.get("/models")
        response.raise_for_status()
        payload = response.json()
        return [str(item["id"]) for item in payload.get("data", [])]

    @property
    def model_name(self) -> str:
        """Resolve a configured alias to the provider's currently exposed model."""

        if self._resolved_model_name is not None:
            return self._resolved_model_name
        configured = self.settings.llm_model_name
        try:
            available = self.models()
        except Exception:
            available = []

        if not available or configured in available:
            self._resolved_model_name = configured
        else:
            compatible = sorted(
                name for name in available if name.startswith(configured + "-")
            )
            if compatible:
                self._resolved_model_name = compatible[0]
            else:
                self._resolved_model_name = configured
        return self._resolved_model_name

    @property
    def current_model_name(self) -> str:
        """Return lineage value without an extra provider request."""

        return self._resolved_model_name or self.settings.llm_model_name

    @property
    def last_usage(self) -> dict[str, float]:
        """Return provider-reported usage for the most recent completion."""

        return dict(self._last_usage)

    @property
    def total_usage(self) -> dict[str, float]:
        """Return accumulated provider-reported usage for this client session."""

        return dict(self._total_usage)

    def complete_json(
        self,
        *,
        system: str,
        user: str,
        response_model: type[ModelT],
        temperature: float = 1.0,
        max_tokens: int | None = None,
        metadata: dict[str, Any] | None = None,
        strict_schema: bool = True,
        name: str | None = None,
        max_retries: int | None = None,
        timeout_seconds: float | None = None,
    ) -> ModelT:
        return _JsonCompletion(
            self,
            system=system,
            user=user,
            response_model=response_model,
            temperature=temperature,
            max_tokens=max_tokens,
            metadata=metadata,
            strict_schema=strict_schema,
            name=name,
            max_retries=max_retries,
            timeout_seconds=timeout_seconds,
        ).run()

    def chat_turn(
        self,
        *,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        temperature: float = 0.2,
        max_tokens: int | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> StepResult:
        """Perform a single chat turn optionally supplying tools for agentic exploration."""
        body: dict[str, Any] = {
            "model": self.model_name,
            "temperature": temperature,
            "messages": messages,
        }
        if tools:
            body["tools"] = tools
            body["tool_choice"] = "auto"
        if max_tokens is None:
            max_tokens = self.settings.llm_default_max_tokens
        body["max_tokens"] = max_tokens

        generation_metadata = {
            **(metadata or {}),
            "temperature": temperature,
            "max_tokens": max_tokens,
            # Tool names only: the full JSON schemas are already in the request.
            "tools": [
                str((t.get("function") or {}).get("name", "?"))
                for t in tools or []
                if isinstance(t, dict)
            ],
            "resolved_model": self.current_model_name,
        }
        with LangfuseTracer.trace_generation(
            name=f"llm:{generation_metadata.get('task_name', 'chat_turn')}",
            model=self.model_name,
            input_messages=messages,
            metadata=generation_metadata,
        ) as observation:
            response = self._post_with_retries(body)
            response.raise_for_status()
            payload = response.json()
            self._record_usage(payload)
            if observation is not None:
                prompt_tok = int(self._last_usage.get("prompt_tokens", 0))
                completion_tok = int(self._last_usage.get("completion_tokens", 0))
                served_model = str(payload.get("model") or self.current_model_name)
                observation.update(
                    output=payload.get("choices", []),
                    model=served_model,
                    usage_details={
                        "input": prompt_tok,
                        "output": completion_tok,
                        "total": int(self._last_usage.get("total_tokens", 0))
                        or prompt_tok + completion_tok,
                    },
                    cost_details=compute_model_cost(
                        served_model,
                        prompt_tokens=prompt_tok,
                        completion_tokens=completion_tok,
                    ),
                    metadata={
                        **generation_metadata,
                        "response_id": payload.get("id"),
                        "response_status": response.status_code,
                    },
                )

        choices = payload.get("choices") or []
        if not choices:
            return StepResult(
                content=None, tool_calls=[], assistant_message={}, finish_reason="stop"
            )

        choice = choices[0]
        msg = choice.get("message") or {}
        raw_tool_calls = msg.get("tool_calls") or []
        parsed_tool_calls: list[dict[str, Any]] = []
        for tc in raw_tool_calls:
            if not isinstance(tc, dict):
                continue
            fn = tc.get("function") or {}
            parsed_tool_calls.append(
                {
                    "id": tc.get("id", ""),
                    "name": fn.get("name", ""),
                    "arguments": fn.get("arguments", "{}"),
                }
            )

        return StepResult(
            content=msg.get("content"),
            tool_calls=parsed_tool_calls,
            assistant_message=msg,
            finish_reason=choice.get("finish_reason", "stop"),
        )

    def close(self) -> None:
        self._client.close()
        LangfuseTracer.flush()

    def _sleep_backoff(self, attempt: int) -> None:
        delay = compute_llm_exponential_backoff(
            attempt,
            initial_backoff=getattr(self.settings, "llm_retry_initial_backoff", 1.0),
            factor=getattr(self.settings, "llm_retry_backoff_factor", 2.0),
            max_backoff=getattr(self.settings, "llm_retry_max_backoff", 32.0),
        )
        time.sleep(delay)

    def _post_with_retries(
        self, body: dict[str, Any], max_retries: int | None = None
    ) -> httpx.Response:
        """Retry only transient provider failures with a bounded exponential backoff."""

        attempts = (
            max_retries if max_retries is not None else self.settings.llm_max_retries
        ) + 1
        last_failure = "unknown transient provider failure"
        for attempt in range(attempts):
            try:
                response = self._client.post("/chat/completions", json=body)
            except httpx.HTTPError as exc:
                last_failure = f"{type(exc).__name__}: {exc}"
                if attempt == attempts - 1:
                    raise LLMContractError(
                        f"LLM provider request failed ({last_failure})"
                    ) from exc
                logger.warning(
                    "LLM request failed (%s); retry %d/%d",
                    last_failure,
                    attempt + 1,
                    attempts - 1,
                )
                self._sleep_backoff(attempt)
                continue
            if response.status_code not in {429, *range(500, 600)}:
                return response
            body_preview = response.text.strip().replace("\n", " ")[:256]
            last_failure = f"HTTP {response.status_code}"
            if body_preview:
                last_failure += f": {body_preview}"
            if attempt == attempts - 1:
                raise LLMContractError(
                    f"LLM provider remained unavailable ({last_failure})"
                )
            logger.warning(
                "LLM provider unavailable (%s); retry %d/%d",
                last_failure,
                attempt + 1,
                attempts - 1,
            )
            self._sleep_backoff(attempt)
        raise LLMContractError(
            f"LLM provider request did not complete ({last_failure})"
        )

    def _record_usage(self, payload: object) -> None:
        if not isinstance(payload, dict) or not isinstance(payload.get("usage"), dict):
            self._last_usage = {}
            return
        raw_usage = payload["usage"]
        usage: dict[str, float] = {}
        for name in (
            "prompt_tokens",
            "completion_tokens",
            "total_tokens",
            "input_tokens",
            "output_tokens",
            "cost",
            "total_cost",
            "cost_usd",
        ):
            value = raw_usage.get(name)
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                usage[name] = float(value)
        prompt_val = usage.get("prompt_tokens", usage.get("input_tokens", 0.0))
        comp_val = usage.get("completion_tokens", usage.get("output_tokens", 0.0))
        usage["total_tokens"] = float(int(prompt_val) + int(comp_val))
        self._last_usage = usage
        for name, value in usage.items():
            self._total_usage[name] = self._total_usage.get(name, 0) + value

    def __enter__(self) -> "OpenAICompatibleClient":
        return self

    def __exit__(self, *_: object) -> None:
        self.close()


def compute_llm_exponential_backoff(
    attempt: int,
    initial_backoff: float = 1.0,
    factor: float = 2.0,
    max_backoff: float = 32.0,
    jitter: bool = True,
    fast_test: bool | None = None,
) -> float:
    """Compute exponential backoff delay with optional jitter and fast test mode."""
    if fast_test is None:
        fast_test = "PYTEST_CURRENT_TEST" in os.environ

    if fast_test:
        return 0.001

    base_delay = initial_backoff * (factor**attempt)
    clamped_delay = min(max_backoff, base_delay)
    if jitter:
        clamped_delay += random.uniform(0.05, 0.5)
    return min(max_backoff, clamped_delay)


def _first_cli_proxy_api_key(path: Path) -> str | None:
    """Read only the API-key list from local cli-proxy config in memory."""

    try:
        content = path.read_text(encoding="utf-8")
    except OSError:
        return None

    try:
        import yaml  # type: ignore[import-untyped]

        cfg = yaml.safe_load(content)
        if isinstance(cfg, dict):
            access = cfg.get("access")
            keys = None
            if isinstance(access, dict):
                keys = access.get("api-keys") or access.get("api_keys")
            if not keys:
                keys = cfg.get("api-keys") or cfg.get("api_keys")
            if isinstance(keys, list) and keys:
                first = str(keys[0]).strip().strip("'\"")
                if first:
                    return first
    except Exception:
        logger.debug(
            "Suppressed exception in _first_cli_proxy_api_key()", exc_info=True
        )
        pass

    in_api_keys = False
    for line in content.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if stripped in ("api-keys:", "api_keys:"):
            in_api_keys = True
            continue
        if in_api_keys and stripped.startswith("-"):
            value = stripped[1:].strip().strip("'\"")
            if value:
                return value
        if in_api_keys and not line.startswith((" ", "\t")):
            in_api_keys = False
    return None
