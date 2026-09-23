"""OpenAI-compatible structured-output client."""

from __future__ import annotations

import json
import re
import time
from pathlib import Path
from typing import Any, TypeVar

import httpx
from pydantic import BaseModel, ValidationError

from brain_research.application.tracing import LangfuseTracer, compute_model_cost
from brain_research.config import Settings

ModelT = TypeVar("ModelT", bound=BaseModel)


class LLMContractError(Exception):
    """Raised when the provider response violates the structured contract."""


class OpenAICompatibleClient:
    """Small provider-neutral client for the local ``cli-proxy-api``."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._resolved_model_name: str | None = None
        self._last_usage: dict[str, float] = {}
        self._total_usage: dict[str, float] = {}
        self._client = httpx.Client(
            base_url=settings.llm_base_url.rstrip("/"),
            timeout=settings.llm_timeout_seconds,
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
    ) -> ModelT:
        schema = response_model.model_json_schema()
        body: dict[str, Any] = {
            "model": self.model_name,
            "temperature": temperature,
            "messages": [
                {"role": "system", "content": system},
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
        if max_tokens is not None:
            body["max_tokens"] = max_tokens

        generation_metadata: dict[str, Any] = {
            "response_model": response_model.__name__,
            "temperature": temperature,
            **(metadata or {}),
        }
        if max_tokens is not None:
            generation_metadata["max_tokens"] = max_tokens
        generation_metadata.update(
            {
                "configured_model": self.settings.llm_model_name,
                "resolved_model": self.current_model_name,
                "strict_schema": strict_schema,
                "provider_base_url": self.settings.llm_base_url.rstrip("/"),
            }
        )

        fallback_used = False
        response_status: int | None = None
        response_id: str | None = None
        effective_name = name or f"llm:{response_model.__name__}"
        generation_metadata["operation_name"] = effective_name
        with LangfuseTracer.trace_generation(
            name=effective_name,
            model=self.model_name,
            input_messages=body["messages"],
            metadata=generation_metadata,
        ) as generation_obs:
            response = self._post_with_retries(body)
            response_status = response.status_code
            if strict_schema and response.status_code in {400, 422}:
                # Some compatible proxies expose JSON mode but not the newer
                # json_schema response format.  Pydantic remains the final contract.
                fallback_body = {
                    **body,
                    "response_format": {"type": "json_object"},
                }
                response = self._post_with_retries(fallback_body)
                fallback_used = True
                response_status = response.status_code
            try:
                response.raise_for_status()
            except httpx.HTTPError as exc:
                raise LLMContractError(
                    "LLM provider returned an unusable response"
                ) from exc
            payload = response.json()
            raw_response_id = payload.get("id") if isinstance(payload, dict) else None
            response_id = str(raw_response_id) if raw_response_id is not None else None
            self._record_usage(payload)
            try:
                content = payload["choices"][0]["message"]["content"]
                parsed = _parse_json_content(content)
                result = response_model.model_validate(parsed)
                if generation_obs is not None and hasattr(generation_obs, "update"):
                    try:
                        prompt_tok = int(self._last_usage.get("prompt_tokens", 0))
                        completion_tok = int(self._last_usage.get("completion_tokens", 0))
                        usage_details = {
                            "input": prompt_tok,
                            "output": completion_tok,
                            "total": prompt_tok + completion_tok,
                        }
                        cost_details = {
                            key: float(self._last_usage[key])
                            for key in ("cost", "total_cost", "cost_usd")
                            if key in self._last_usage
                        }
                        if not cost_details and (prompt_tok > 0 or completion_tok > 0):
                            cost_details = compute_model_cost(
                                self.model_name or self.settings.llm_model_name,
                                prompt_tokens=prompt_tok,
                                completion_tokens=completion_tok,
                            )
                        total_cost = cost_details.get("total", 0.0) if cost_details else 0.0
                        update_kwargs: dict[str, Any] = {
                            "output": result.model_dump(mode="json"),
                            "usage_details": usage_details,
                            "metadata": {
                                **generation_metadata,
                                "response_status": response_status,
                                "response_id": response_id,
                                "fallback_json_mode": fallback_used,
                                "usage_present": bool(self._last_usage),
                                "totalCost": total_cost,
                                "usageDetails": usage_details,
                            },
                        }
                        if cost_details:
                            update_kwargs["cost_details"] = cost_details
                        generation_obs.update(**update_kwargs)
                    except Exception:
                        pass
                return result
            except (
                KeyError,
                IndexError,
                TypeError,
                json.JSONDecodeError,
                ValidationError,
            ) as exc:
                raise LLMContractError(
                    f"structured completion did not match {response_model.__name__}"
                ) from exc

    def close(self) -> None:
        self._client.close()
        LangfuseTracer.flush()

    def _post_with_retries(self, body: dict[str, Any]) -> httpx.Response:
        """Retry only transient provider failures with a bounded backoff."""

        attempts = self.settings.llm_max_retries + 1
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
                _bounded_backoff(attempt)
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
            _bounded_backoff(attempt)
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
    fenced = re.fullmatch(r"```(?:json)?\s*(.*?)\s*```", cleaned, flags=re.DOTALL)
    return json.loads(fenced.group(1) if fenced else cleaned)


def _bounded_backoff(attempt: int) -> None:
    """Keep transient retries short and deterministic for the run budget."""

    time.sleep(min(2**attempt, 4))


def _first_cli_proxy_api_key(path: Path) -> str | None:
    """Read only the API-key list from local cli-proxy config in memory."""

    in_api_keys = False
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return None
    for line in lines:
        stripped = line.strip()
        if stripped == "api-keys:":
            in_api_keys = True
            continue
        if in_api_keys and stripped.startswith("-"):
            value = stripped[1:].strip().strip("'\"")
            return value or None
        if in_api_keys and stripped and not line.startswith((" ", "\t")):
            in_api_keys = False
    return None
