"""Small built-in CDP runner used when the optional browser-use CLI is absent.

The runner deliberately accepts only the operation comment emitted by
``browser_use.py``.  It never logs cookies or credentials and it never fills
login, MFA, CAPTCHA, or consent fields.
"""

from __future__ import annotations

import json
import re
import sys
import time
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlparse
from urllib.request import Request, urlopen

from websockets.sync.client import connect

from brain_research.domain.models import normalize_metric_sets


class RunnerError(Exception):
    """Raised when CDP or the observed page violates the safe contract."""


class AuthenticationRequiredError(RunnerError):
    """Raised when the browser/API session is not authenticated."""


class CdpSession:
    """Minimal synchronous CDP client for one page target."""

    def __init__(self, websocket_url: str) -> None:
        self.websocket_url = websocket_url
        self.socket: Any = None
        self.next_id = 0

    def __enter__(self) -> "CdpSession":
        self.socket = connect(
            self.websocket_url,
            open_timeout=10,
            close_timeout=5,
            max_size=16 * 1024 * 1024,
        )
        return self

    def __exit__(self, *_: object) -> None:
        if self.socket is not None:
            self.socket.close()

    def command(
        self, method: str, params: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        if self.socket is None:
            raise RunnerError("CDP session is not open")
        self.next_id += 1
        command_id = self.next_id
        self.socket.send(
            json.dumps(
                {"id": command_id, "method": method, "params": params or {}},
                separators=(",", ":"),
            )
        )
        while True:
            message = json.loads(self.socket.recv(timeout=30))
            if message.get("id") != command_id:
                continue
            if "error" in message:
                raise RunnerError(f"CDP command failed: {method}")
            result = message.get("result", {})
            return result if isinstance(result, dict) else {}

    def evaluate(self, expression: str) -> Any:
        result = self.command(
            "Runtime.evaluate",
            {
                "expression": expression,
                "returnByValue": True,
                "awaitPromise": True,
            },
        )
        remote = result.get("result", {})
        if not isinstance(remote, dict):
            return None
        if "exceptionDetails" in result:
            raise RunnerError("page JavaScript evaluation failed")
        return remote.get("value")


def main() -> int:
    try:
        request = _read_request(sys.stdin.read())
        result = _run(request)
    except AuthenticationRequiredError:
        result = {"kind": "auth_required"}
    except RunnerError as exc:
        result = {"kind": "error", "reason": str(exc)}
    except (HTTPError, URLError, TimeoutError, OSError, ValueError, KeyError) as exc:
        result = {"kind": "error", "reason": type(exc).__name__}
    print("WQB_RESULT:" + json.dumps(result, separators=(",", ":")))
    return 0


def _read_request(source: str) -> dict[str, str]:
    for line in source.splitlines():
        if not line.startswith("# WQB_REQUEST:"):
            continue
        payload = json.loads(line.removeprefix("# WQB_REQUEST:").strip())
        if not isinstance(payload, dict) or not isinstance(
            payload.get("operation"), str
        ):
            raise RunnerError("invalid CDP runner request")
        return {key: value for key, value in payload.items() if isinstance(value, str)}
    raise RunnerError("missing CDP runner request")


def _run(request: dict[str, str]) -> dict[str, Any]:
    cdp_url = _required_env("WQB_CDP_URL")
    operation = request["operation"]
    platform_url = request.get("platform_url", "https://platform.worldquantbrain.com")
    target_url = (
        platform_url.rstrip("/") + "/simulate"
        if operation in {"simulate", "submit"}
        else platform_url
    )
    websocket_url = _page_websocket(cdp_url, target_url)
    with CdpSession(websocket_url) as session:
        session.command("Page.enable")
        session.command("Runtime.enable")
        if operation == "catalog":
            return _catalog(session, request["api_base_url"])
        if operation == "reconcile":
            return _reconcile(session, request["api_base_url"], request["alpha_id"])
        if operation == "simulate":
            return _simulate(
                session,
                platform_url,
                request["expression"],
                request["api_base_url"],
            )
        if operation == "submit":
            return _submit(
                session,
                platform_url,
                request["alpha_id"],
                request["api_base_url"],
            )
    raise RunnerError("unsupported CDP runner operation")


def _page_websocket(cdp_url: str, target_url: str) -> str:
    parsed = urlparse(cdp_url)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise RunnerError("WQB_CDP_URL must be an HTTP Chrome debugging endpoint")
    base = cdp_url.rstrip("/")
    targets = _http_json(base + "/json/list")
    if not isinstance(targets, list):
        raise RunnerError("CDP target list is invalid")
    target = _new_target(base, target_url)
    if target is None:
        target = next(
            (
                item
                for item in targets
                if isinstance(item, dict)
                and item.get("type") == "page"
                and isinstance(item.get("webSocketDebuggerUrl"), str)
            ),
            None,
        )
    if not isinstance(target, dict) or not isinstance(
        target.get("webSocketDebuggerUrl"), str
    ):
        raise RunnerError("no Chrome page target is available")
    websocket_url = target.get("webSocketDebuggerUrl")
    if not isinstance(websocket_url, str):
        raise RunnerError("Chrome page target has no websocket URL")
    return websocket_url


def _new_target(base: str, target_url: str) -> dict[str, Any] | None:
    request = Request(
        f"{base}/json/new?{quote(target_url, safe='')}",
        method="PUT",
    )
    try:
        value = _http_json(request)
    except HTTPError, URLError, TimeoutError:
        return None
    return value if isinstance(value, dict) else None


def _http_json(request: str | Request) -> Any:
    with urlopen(request, timeout=10) as response:
        return json.load(response)


def _required_env(name: str) -> str:
    import os

    value = os.environ.get(name, "").strip()
    if not value:
        raise RunnerError(f"{name} is not configured")
    return value


def _navigate(session: CdpSession, url: str) -> None:
    session.command("Page.navigate", {"url": url})
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        ready = session.evaluate("document.readyState")
        if ready in {"interactive", "complete"}:
            return
        time.sleep(0.25)
    raise RunnerError("page navigation timed out")


def _body(session: CdpSession) -> str:
    value = session.evaluate("document.body?.innerText || ''")
    return value if isinstance(value, str) else ""


def _wait_for(session: CdpSession, expression: str, timeout: float = 30) -> Any:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        value = session.evaluate(expression)
        if value:
            return value
        time.sleep(0.25)
    raise RunnerError("required page element did not appear")


def _page_gate(session: CdpSession) -> dict[str, Any] | None:
    lower = _body(session).lower()
    if any(
        token in lower for token in ("sign in", "log in", "authentication required")
    ):
        return {"kind": "auth_required"}
    if "cookie" in lower and any(
        token in lower for token in ("accept", "reject", "preferences")
    ):
        return {"kind": "blocked", "reason": "interactive_consent_gate"}
    if any(token in lower for token in ("captcha", "multi-factor", "mfa")):
        return {"kind": "blocked", "reason": "interactive_security_gate"}
    return None


def _cookies(session: CdpSession) -> str:
    payload = session.command("Network.getAllCookies")
    raw = payload.get("cookies", [])
    if not isinstance(raw, list):
        return ""
    pairs = []
    for item in raw:
        if not isinstance(item, dict) or not str(item.get("domain", "")).endswith(
            "worldquantbrain.com"
        ):
            continue
        if isinstance(item.get("name"), str) and isinstance(item.get("value"), str):
            pairs.append(f"{item['name']}={item['value']}")
    return "; ".join(pairs)


def _api_get(session: CdpSession, base: str, path: str) -> Any:
    request = Request(
        base.rstrip("/") + path,
        headers={
            "Cookie": _cookies(session),
            "Accept": "application/json",
            "User-Agent": "WorldQuantBrainResearch/0.1",
        },
    )
    try:
        return _http_json(request)
    except HTTPError as exc:
        if exc.code in {401, 403}:
            raise AuthenticationRequiredError from exc
        raise


def _records(payload: Any) -> list[dict[str, Any]]:
    if isinstance(payload, list):
        return [item for item in payload if isinstance(item, dict)]
    if isinstance(payload, dict):
        for key in ("results", "alphas", "data", "items"):
            value = payload.get(key)
            if isinstance(value, list):
                return [item for item in value if isinstance(item, dict)]
    return []


def _alpha_id(item: dict[str, Any]) -> str | None:
    for key in ("id", "alpha_id", "alphaId"):
        value = item.get(key)
        if isinstance(value, str):
            return value
    return None


def _numeric_metrics(block: Any) -> dict[str, float]:
    if not isinstance(block, dict):
        return {}
    names = {
        "sharpe",
        "fitness",
        "turnover",
        "drawdown",
        "margin",
        "returns",
        "selfCorrelation",
    }
    return {
        name: float(value)
        for name, value in block.items()
        if name in names
        and isinstance(value, (int, float))
        and not isinstance(value, bool)
    }


def _metric_sets(item: dict[str, Any]) -> dict[str, dict[str, float]]:
    if not isinstance(item, dict):
        return {}
    raw_sets = {
        name: metrics
        for name in ("train", "test", "is", "os")
        if (metrics := _numeric_metrics(item.get(name)))
    }
    raw_metrics = _numeric_metrics(item.get("metrics"))
    _, clean_sets = normalize_metric_sets(raw_metrics, raw_sets)
    return clean_sets


def _alpha_result(item: dict[str, Any]) -> dict[str, Any]:
    metric_sets = _metric_sets(item)
    metrics = metric_sets.get("train") or metric_sets.get("is") or {}
    quality = item.get("grade") or item.get("quality")
    return {
        "metrics": metrics,
        "metric_sets": metric_sets,
        "quality_grade": quality if isinstance(quality, str) else None,
        "checks": [],
    }


def _find_alpha(session: CdpSession, base: str, alpha_id: str) -> dict[str, Any] | None:
    payload = _api_get(session, base, "/users/self/alphas?limit=50&offset=0")
    for item in _records(payload):
        if _alpha_id(item) == alpha_id:
            return item
    return None


def _catalog(session: CdpSession, base: str) -> dict[str, Any]:
    gate = _page_gate(session)
    if gate is not None:
        return gate
    return {
        "kind": "catalog",
        "operators": _api_get(session, base, "/operators"),
        "fields": _api_get(session, base, "/data-fields/summary"),
        "observed_at": "browser-session",
    }


def _reconcile(session: CdpSession, base: str, alpha_id: str) -> dict[str, Any]:
    item = _find_alpha(session, base, alpha_id)
    if item is None:
        return {"kind": "not_found"}
    return {"kind": "alpha_reconciled", "alpha_id": alpha_id, **_alpha_result(item)}


def _simulate(
    session: CdpSession, platform: str, expression: str, base: str
) -> dict[str, Any]:
    _navigate(session, platform.rstrip("/") + "/simulate")
    gate = _page_gate(session)
    if gate is not None:
        return gate
    _wait_for(session, "document.querySelector('textarea.inputarea')")
    set_value = session.evaluate(
        """(() => {
          const editor = document.querySelector('textarea.inputarea');
          if (!editor) return false;
          const setter = Object.getOwnPropertyDescriptor(
            HTMLTextAreaElement.prototype, 'value'
          ).set;
          setter.call(editor, EXPRESSION);
          editor.dispatchEvent(new Event('input', {bubbles: true}));
          editor.dispatchEvent(new Event('change', {bubbles: true}));
          return editor.value;
        })()""".replace("EXPRESSION", json.dumps(expression))
    )
    if str(set_value).strip() != expression:
        return {"kind": "error", "reason": "expression_not_present"}
    clicked = session.evaluate(
        """(() => {
          const button = document.querySelector('button.editor-simulate-button-text')
            || [...document.querySelectorAll('button')].find(
              item => item.textContent?.trim() === 'Simulate'
            );
          if (!button || button.disabled) return false;
          button.click(); return true;
        })()"""
    )
    if clicked is not True:
        return {"kind": "error", "reason": "simulate_button_not_ready"}
    deadline = time.monotonic() + 240
    while time.monotonic() < deadline:
        body = _body(session)
        match = re.search(r"Alpha\s*ID\s*[:#]?\s*([A-Za-z0-9_-]+)", body, flags=re.I)
        if (
            match
            and re.search(r"Sharpe", body, flags=re.I)
            and re.search(r"Fitness", body, flags=re.I)
        ):
            alpha_id = match.group(1)
            item = _find_alpha(session, base, alpha_id)
            if item is not None and _alpha_result(item)["metrics"]:
                return {
                    "kind": "simulation",
                    "alpha_id": alpha_id,
                    "metrics_source": "worldquant_api",
                    **_alpha_result(item),
                }
            return {
                "kind": "simulation",
                "alpha_id": alpha_id,
                "metrics": _body_metrics(body),
                "metrics_source": "ui",
            }
        time.sleep(1)
    return {"kind": "timeout"}


def _body_metrics(body: str) -> dict[str, float]:
    metrics: dict[str, float] = {}
    for name in ("sharpe", "fitness", "turnover", "drawdown", "margin"):
        match = re.search(rf"{name}\s*(?:[: ]+)?(-?\d+(?:\.\d+)?)", body, flags=re.I)
        if match:
            metrics[name] = float(match.group(1))
    return metrics


def _submit(
    session: CdpSession, platform: str, alpha_id: str, base: str
) -> dict[str, Any]:
    current_url = session.evaluate("location.href")
    if not isinstance(current_url, str) or "worldquantbrain.com" not in current_url:
        _navigate(session, platform.rstrip("/") + "/simulate")
    gate = _page_gate(session)
    if gate is not None:
        return gate
    clicked = _wait_for(
        session,
        """(() => {
          const button = [...document.querySelectorAll('button')].find(
            item => item.textContent?.trim() === 'Submit Alpha'
          );
          return Boolean(button && !button.disabled);
        })()""",
        timeout=30,
    )
    if clicked is not True:
        return {"kind": "blocked", "reason": "submit_button_not_ready"}
    session.evaluate(
        """(() => {
          const button = [...document.querySelectorAll('button')].find(
            item => item.textContent?.trim() === 'Submit Alpha'
          );
          if (!button || button.disabled) return false;
          button.click(); return true;
        })()"""
    )
    confirmation = _wait_for(
        session,
        """(() => {
          const labels = new Set(['Confirm', 'Confirm Submit']);
          const button = [...document.querySelectorAll('button')].find(
            item => labels.has(item.textContent?.trim())
          );
          return Boolean(button && !button.disabled);
        })()""",
        timeout=15,
    )
    if confirmation is not True:
        return {"kind": "blocked", "reason": "confirmation_not_ready"}
    confirmation_clicked = session.evaluate(
        """(() => {
          const labels = new Set(['Confirm', 'Confirm Submit']);
          const button = [...document.querySelectorAll('button')].find(
            item => labels.has(item.textContent?.trim())
          );
          if (!button || button.disabled) return false;
          button.click(); return true;
        })()"""
    )
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        body = _body(session).lower()
        if any(token in body for token in ("captcha", "multi-factor", "mfa")):
            return {"kind": "timeout"}
        item = _find_alpha(session, base, alpha_id)
        if item is not None:
            status = _status(item)
            if status in {"SUBMITTED", "ACCEPTED", "ACTIVE"}:
                return {
                    "kind": "submission",
                    "submitted": True,
                    "alpha_id": alpha_id,
                    "external_status": status,
                    "confirmation_clicked": confirmation_clicked,
                }
            if status == "UNSUBMITTED":
                return {
                    "kind": "submission",
                    "submitted": False,
                    "alpha_id": alpha_id,
                    "external_status": status,
                    "confirmation_clicked": confirmation_clicked,
                }
        time.sleep(1)
    return {"kind": "timeout"}


def _status(item: dict[str, Any]) -> str | None:
    for key in ("status", "state", "submissionStatus"):
        value = item.get(key)
        if isinstance(value, str):
            return value.upper()
    return None


if __name__ == "__main__":
    raise SystemExit(main())
