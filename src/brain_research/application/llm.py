"""OpenAI-compatible structured-output client."""

from __future__ import annotations

import json
import logging
import os
import random
import re
import time
from pathlib import Path
from typing import Any, Generic, TypeVar

import httpx
from pydantic import BaseModel, ValidationError

from brain_research.application.tracing import compute_model_cost
from brain_research.application.tracing_core import LangfuseTracer
from brain_research.config import Settings
from brain_research.domain.run_events import PROGRESS_LOGGER_NAME
from brain_research.llm_contracts.base import StepResult

logger = logging.getLogger(__name__)

_MAX_TRACED_FAILURES = 5


ModelT = TypeVar("ModelT", bound=BaseModel)


def _system_with_schema(system: str, schema: dict[str, Any]) -> str:
    """Append the JSON schema to a system prompt for providers lacking schema-constrained decoding."""
    return (
        f"{system}\n\nRESPONSE JSON SCHEMA (return one JSON object that validates against it, "
        f"with no surrounding prose):\n{json.dumps(schema, separators=(',', ':'))}"
    )


class LLMContractError(Exception):
    """Raised when the provider response violates the structured contract."""


class _JsonCompletion(Generic[ModelT]):
    """One structured completion: request building, retrying transport and parsing."""

    def __init__(
        self,
        client: "OpenAICompatibleClient",
        *,
        system: str,
        user: str,
        response_model: type[ModelT],
        temperature: float,
        max_tokens: int | None,
        metadata: dict[str, Any] | None,
        strict_schema: bool,
        name: str | None,
        max_retries: int | None,
        timeout_seconds: float | None = None,
    ) -> None:
        self.client = client
        self.timeout_seconds = timeout_seconds
        self.response_model = response_model
        self.strict_schema = strict_schema
        schema = response_model.model_json_schema()
        # json_object mode does not transport the schema, so the prompt must carry it.
        self.json_object_system = _system_with_schema(system, schema)
        self.body: dict[str, Any] = {
            "model": client.settings.llm_task_models.get(
                response_model.__name__, client.model_name
            ),
            "temperature": temperature,
            "messages": [
                {
                    "role": "system",
                    "content": system if strict_schema else self.json_object_system,
                },
                {"role": "user", "content": user},
            ],
            "response_format": (
                {
                    "type": "json_schema",
                    "json_schema": {
                        "name": response_model.__name__,
                        "strict": True,
                        "schema": schema,
                    },
                }
                if strict_schema
                else {"type": "json_object"}
            ),
        }
        if max_tokens is None:
            max_tokens = client.settings.llm_default_max_tokens
        self.body["max_tokens"] = max_tokens
        self.effective_name = name or f"llm:{response_model.__name__}"
        self.generation_metadata = self._generation_metadata(
            temperature, max_tokens, metadata
        )
        self.attempts = (
            max_retries if max_retries is not None else client.settings.llm_max_retries
        ) + 1
        self.last_failure = "unknown transient provider failure"
        self.current_body = dict(self.body)
        self.fallback_used = False
        self.response_status: int | None = None
        self.response_id: str | None = None
        self.attempt = 0
        self.attempt_failures: list[str] = []
        self.generation_obs: Any = None
        self.response: httpx.Response
        self.run_log: Any = None

    def _generation_metadata(
        self,
        temperature: float,
        max_tokens: int | None,
        metadata: dict[str, Any] | None,
    ) -> dict[str, Any]:
        """Trace metadata describing the request and the configured provider."""
        settings = self.client.settings
        generation_metadata: dict[str, Any] = {
            "response_model": self.response_model.__name__,
            "temperature": temperature,
            **(metadata or {}),
        }
        if max_tokens is not None:
            generation_metadata["max_tokens"] = max_tokens
        generation_metadata.update(
            {
                "configured_model": settings.llm_model_name,
                "resolved_model": self.client.current_model_name,
                "strict_schema": self.strict_schema,
                "provider_base_url": settings.llm_base_url.rstrip("/"),
            }
        )
        generation_metadata["operation_name"] = self.effective_name
        return generation_metadata

    def run(self) -> ModelT:
        from brain_research.application.run_logging import active_run_log

        self.run_log = active_run_log()
        if self.run_log is not None:
            self.run_log.write(
                "llm_request",
                name=self.effective_name,
                model=self.client.model_name,
                messages=self.body["messages"],
                request_body=self.body,
                metadata=self.generation_metadata,
            )
        with LangfuseTracer.trace_generation(
            name=self.effective_name,
            model=self.client.model_name,
            input_messages=self.body["messages"],
            metadata=self.generation_metadata,
        ) as self.generation_obs:
            for self.attempt in range(self.attempts):
                result = self._attempt()
                if result is not None:
                    return result
                self.attempt_failures.append(
                    f"attempt {self.attempt + 1}: {self.last_failure}"[:240]
                )
            raise LLMContractError(
                f"LLM provider request did not complete after {self.attempts} attempts ({self.last_failure})"
            )

    def _is_last_attempt(self) -> bool:
        return self.attempt == self.attempts - 1

    def _request_timeout(self) -> httpx.Timeout | httpx._client.UseClientDefault:
        """Per-request read timeout; connect, write and pool limits stay as configured."""
        if self.timeout_seconds is None:
            return httpx.USE_CLIENT_DEFAULT
        base = self.client._client.timeout
        return httpx.Timeout(
            self.timeout_seconds, connect=base.connect, write=base.write, pool=base.pool
        )

    def _post(self) -> bool:
        """POST the current body; False means a transient transport failure to retry."""
        self.request_started = time.monotonic()
        try:
            self.response = self.client._client.post(
                "/chat/completions",
                json=self.current_body,
                timeout=self._request_timeout(),
            )
        except httpx.HTTPError as exc:
            self.last_failure = f"{type(exc).__name__}: {exc}"
            if self._is_last_attempt():
                raise LLMContractError(
                    f"LLM provider request failed ({self.last_failure})"
                ) from exc
            logger.warning(
                "LLM request for %s failed (%s) after %.0fs; retry %d/%d",
                self.response_model.__name__,
                self.last_failure,
                time.monotonic() - self.request_started,
                self.attempt + 1,
                self.attempts - 1,
            )
            self.client._sleep_backoff(self.attempt)
            return False
        return True

    def _attempt(self) -> ModelT | None:
        """Run one request attempt; None means the attempt failed transiently."""
        if not self._post():
            return None
        self.response_status = self.response.status_code
        if (
            self.strict_schema
            and self.response.status_code in {400, 422}
            and not self.fallback_used
        ):
            # Some providers reject json_schema mode; retry once in json_object mode.
            self.current_body = {
                **self.body,
                "messages": [
                    {"role": "system", "content": self.json_object_system},
                    self.body["messages"][1],
                ],
                "response_format": {"type": "json_object"},
            }
            self.fallback_used = True
            if not self._post():
                return None
            self.response_status = self.response.status_code
        if self._retry_on_unavailable():
            return None
        self._raise_on_error_status()
        self._read_payload()
        return self._parse_result()

    def _preview(self) -> str:
        """HTTP status plus a bounded body preview for failure messages."""
        body_preview = self.response.text.strip().replace("\n", " ")[:256]
        detail = f"HTTP {self.response.status_code}"
        return f"{detail}: {body_preview}" if body_preview else detail

    def _retry_on_unavailable(self) -> bool:
        """True after backing off on 429/5xx; raises once retries are exhausted."""
        if self.response.status_code not in {429, *range(500, 600)}:
            return False
        self.last_failure = self._preview()
        if self._is_last_attempt():
            raise LLMContractError(
                f"LLM provider remained unavailable ({self.last_failure})"
            )
        logger.warning(
            "LLM provider unavailable for %s (%s) after %.0fs; retry %d/%d",
            self.response_model.__name__,
            self.last_failure,
            time.monotonic() - self.request_started,
            self.attempt + 1,
            self.attempts - 1,
        )
        self.client._sleep_backoff(self.attempt)
        return True

    def _raise_on_error_status(self) -> None:
        try:
            self.response.raise_for_status()
        except httpx.HTTPError as exc:
            raise LLMContractError(
                f"LLM provider returned error ({self._preview()})"
            ) from exc

    def _read_payload(self) -> None:
        """Decode the response JSON, log it and record provider usage."""
        self.payload = self.response.json()
        if self.run_log is not None:
            self.run_log.write(
                "llm_response_raw",
                name=self.effective_name,
                attempt=self.attempt,
                status_code=self.response.status_code,
                response=self.payload,
            )
        raw_response_id = (
            self.payload.get("id") if isinstance(self.payload, dict) else None
        )
        self.response_id = str(raw_response_id) if raw_response_id is not None else None
        self.client._record_usage(self.payload)

    def _parse_result(self) -> ModelT | None:
        """Validate the completion content; None means the content must be retried."""
        try:
            content = self.payload["choices"][0]["message"]["content"]
            result = self.response_model.model_validate(_parse_json_content(content))
            self._record_success(result)
        except (
            KeyError,
            IndexError,
            TypeError,
            json.JSONDecodeError,
            ValidationError,
        ) as exc:
            self.last_failure = f"{type(exc).__name__}: {exc}"
            if self._is_last_attempt():
                raise LLMContractError(
                    f"structured completion did not match {self.response_model.__name__} after {self.attempts} attempts ({self.last_failure})"
                ) from exc
            if self._reply_looks_cut_off():
                self._grow_token_budget()
            logger.warning(
                "Structured completion for %s rejected (%s); retry %d/%d",
                self.response_model.__name__,
                str(exc)[:240].replace("\n", " "),
                self.attempt + 1,
                self.attempts - 1,
            )
            self.client._sleep_backoff(self.attempt)
            return None
        return result

    def _reply_looks_cut_off(self) -> bool:
        """True when the reply stopped at the budget, came back empty, or ends mid-JSON.

        Reasoning models can spend the whole budget before emitting any text, and not every
        gateway reports ``finish_reason == "length"`` for that, so empty and unterminated
        replies count as cut off too. A complete reply of the wrong shape does not.
        """
        if self._finish_reason() == "length":
            return True
        try:
            content = self.payload["choices"][0]["message"]["content"]
        except KeyError, IndexError, TypeError, AttributeError:
            return False
        if content is None or not str(content).strip():
            return True
        try:
            _parse_json_content(content)
        except json.JSONDecodeError:
            return True
        return False

    def _finish_reason(self) -> str | None:
        """Provider finish_reason of the current reply, when present."""
        try:
            reason = self.payload["choices"][0].get("finish_reason")
        except KeyError, IndexError, TypeError, AttributeError:
            return None
        return str(reason) if reason is not None else None

    def _grow_token_budget(self) -> None:
        """Double max_tokens for the retry of a reply truncated at the budget."""
        current = self.current_body.get("max_tokens")
        if not isinstance(current, int):
            return
        grown = min(current * 2, self.client.settings.llm_max_completion_tokens)
        if grown <= current:
            return
        logger.warning(
            "Structured completion for %s was truncated at max_tokens=%d; retrying with %d",
            self.response_model.__name__,
            current,
            grown,
        )
        self.body = {**self.body, "max_tokens": grown}
        self.current_body = {**self.current_body, "max_tokens": grown}

    def _record_success(self, result: ModelT) -> None:
        """Log the parsed output and attach usage and cost to the trace generation."""
        usage = self.client._last_usage
        # One line per completed call so per-task latency can be measured from the run log.
        logging.getLogger(PROGRESS_LOGGER_NAME).info(
            "LLM request for %s completed in %.0fs (attempt %d, %d in / %d out tokens)",
            self.response_model.__name__,
            time.monotonic() - self.request_started,
            self.attempt + 1,
            int(usage.get("prompt_tokens", 0)),
            int(usage.get("completion_tokens", 0)),
        )
        if self.run_log is not None:
            self.run_log.write(
                "llm_output_parsed",
                name=self.effective_name,
                output=result.model_dump(mode="json"),
                response_id=self.response_id,
                response_status=self.response_status,
                usage=usage,
                attempt=self.attempt,
            )
        if self.generation_obs is None or not hasattr(self.generation_obs, "update"):
            return
        try:
            prompt_tok = int(usage.get("prompt_tokens", 0))
            completion_tok = int(usage.get("completion_tokens", 0))
            usage_details = {
                "input": prompt_tok,
                "output": completion_tok,
                "total": prompt_tok + completion_tok,
            }
            cost_details = {
                key: float(usage[key])
                for key in ("cost", "total_cost", "cost_usd")
                if key in usage
            }
            # The model that actually answered (gateway fallback-aware), so the
            # generation shows and prices the right model.
            served_model = (
                self.payload.get("model") if isinstance(self.payload, dict) else None
            ) or self.client.current_model_name
            if not cost_details and (prompt_tok > 0 or completion_tok > 0):
                cost_details = compute_model_cost(
                    str(served_model or self.client.settings.llm_model_name),
                    prompt_tokens=prompt_tok,
                    completion_tokens=completion_tok,
                )
            update_kwargs: dict[str, Any] = {
                "output": result.model_dump(mode="json"),
                "usage_details": usage_details,
                "metadata": {
                    **self.generation_metadata,
                    "response_status": self.response_status,
                    "response_id": self.response_id,
                    "fallback_json_mode": self.fallback_used,
                    "usage_present": bool(usage),
                    "total_attempts": self.attempt + 1,
                    "attempt_failures": self.attempt_failures[-_MAX_TRACED_FAILURES:],
                },
            }
            if served_model:
                update_kwargs["model"] = served_model
            if self.attempt_failures:
                update_kwargs["level"] = "WARNING"
                update_kwargs["status_message"] = (
                    f"succeeded after {len(self.attempt_failures)} retries; last: "
                    f"{self.attempt_failures[-1]}"
                )[:240]
            if cost_details:
                update_kwargs["cost_details"] = cost_details
            self.generation_obs.update(**update_kwargs)
        except Exception:
            logger.debug("Suppressed exception in complete_json()", exc_info=True)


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


def _parse_json_content(content: Any) -> Any:
    if isinstance(content, list):
        content = "".join(
            str(part.get("text", "")) for part in content if isinstance(part, dict)
        )
    if not isinstance(content, str):
        return content
    cleaned = content.strip()
    try:
        return json.loads(cleaned)
    except Exception:
        logger.debug("Suppressed exception in _parse_json_content()", exc_info=True)
        pass
    match_fenced = re.search(r"```(?:json)?\s*(.*?)\s*```", cleaned, flags=re.DOTALL)
    if match_fenced:
        try:
            return json.loads(match_fenced.group(1).strip())
        except Exception:
            logger.debug("Suppressed exception in _parse_json_content()", exc_info=True)
            pass
    match_object = re.search(r"(\{.*\}|\[.*\])", cleaned, flags=re.DOTALL)
    if match_object:
        try:
            return json.loads(match_object.group(1).strip())
        except Exception:
            logger.debug("Suppressed exception in _parse_json_content()", exc_info=True)
            pass
    return json.loads(cleaned)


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
