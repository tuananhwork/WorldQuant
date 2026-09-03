"""Authentication and session resolver for WorldQuant BRAIN direct API access."""

from __future__ import annotations

import json
import logging
from threading import RLock
from typing import Any
from urllib.parse import urlparse
from urllib.request import urlopen

import httpx

from brain_research.application.contracts import (
    BrowserAuthenticationRequiredError,
    BrowserContractError,
)
from brain_research.config import Settings

logger = logging.getLogger(__name__)


class _CdpSession:
    """Minimal synchronous CDP client for cookie extraction."""

    def __init__(self, websocket_url: str) -> None:
        self.websocket_url = websocket_url
        self.socket: Any = None
        self.next_id = 0

    def __enter__(self) -> _CdpSession:
        from websockets.sync.client import connect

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
            raise BrowserContractError("CDP session is not open")
        self.next_id += 1
        command_id = self.next_id
        self.socket.send(
            json.dumps(
                {"id": command_id, "method": method, "params": params or {}},
                separators=(",", ":"),
            )
        )
        while True:
            raw_msg = self.socket.recv(timeout=30)
            message = json.loads(raw_msg)
            if message.get("id") != command_id:
                continue
            if "error" in message:
                raise BrowserContractError(f"CDP command failed: {method}")
            result = message.get("result", {})
            return result if isinstance(result, dict) else {}


def extract_cookies_from_cdp(cdp_url: str) -> str:
    """Fetch authenticated cookies via CDP without touching the DOM."""
    parsed = urlparse(cdp_url)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise BrowserContractError(
            "WQB_CDP_URL must be a valid HTTP Chrome debugging endpoint"
        )

    base = cdp_url.rstrip("/")
    try:
        with urlopen(f"{base}/json/list", timeout=10) as resp:
            targets = json.load(resp)
    except Exception as exc:
        raise BrowserContractError(
            f"Failed to connect to CDP target list at {base}: {exc}"
        ) from exc

    if not isinstance(targets, list):
        raise BrowserContractError("CDP target list is invalid")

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
    if not target or not isinstance(target.get("webSocketDebuggerUrl"), str):
        raise BrowserContractError(
            "No Chrome page target found with WebSocket debugger URL"
        )

    websocket_url = target["webSocketDebuggerUrl"]
    try:
        with _CdpSession(websocket_url) as session:
            payload = session.command("Network.getAllCookies")
            raw = payload.get("cookies", [])
            if not isinstance(raw, list):
                return ""
            pairs: list[str] = []
            for item in raw:
                if not isinstance(item, dict):
                    continue
                domain = str(item.get("domain", ""))
                if not (
                    domain.endswith("worldquantbrain.com") or "worldquant" in domain
                ):
                    continue
                name = item.get("name")
                value = item.get("value")
                if isinstance(name, str) and isinstance(value, str):
                    pairs.append(f"{name}={value}")
            return "; ".join(pairs)
    except Exception as exc:
        raise BrowserContractError(f"Failed to fetch cookies via CDP: {exc}") from exc


class BrainAuthSession:
    """Manages session resolution and validation for direct API calls."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._cached_cookie: str | None = None
        self._lock = RLock()

    def login_with_credentials(self, client: httpx.Client | None = None) -> str:
        """Authenticate with WQB API using email + password
        and extract the session cookie.
        """
        if not self.settings.wqb_email or not self.settings.wqb_password:
            raise BrowserAuthenticationRequiredError(
                "WQB credentials not configured (set WQB_EMAIL and WQB_PASSWORD)"
            )

        email = self.settings.wqb_email.get_secret_value().strip()
        password = self.settings.wqb_password.get_secret_value().strip()
        if not email or not password:
            raise BrowserAuthenticationRequiredError(
                "WQB email and password must not be empty"
            )

        api_url = self.settings.wqb_api_base_url.rstrip("/") + "/authentication"
        headers = {
            "Accept": "application/json",
            "User-Agent": "WorldQuantBrainResearch/0.2",
        }

        def _do_login(http_client: httpx.Client) -> str:
            try:
                resp = http_client.post(
                    api_url,
                    auth=(email, password),
                    headers=headers,
                    timeout=self.settings.wqb_request_timeout_seconds,
                )
            except httpx.RequestError as exc:
                raise BrowserContractError(
                    f"Authentication network request failed: {exc}"
                ) from exc

            if resp.status_code in {401, 403}:
                raise BrowserAuthenticationRequiredError(
                    "WorldQuant Brain credentials authentication failed "
                    "(invalid email or password)"
                )
            if resp.status_code not in {200, 201}:
                raise BrowserContractError(
                    f"Authentication endpoint returned status {resp.status_code}"
                )

            cookie_pairs: list[str] = []
            for name, value in resp.cookies.items():
                cookie_pairs.append(f"{name}={value}")

            cookie_str = "; ".join(cookie_pairs).strip()
            if not cookie_str:
                raise BrowserContractError(
                    "No cookies received from authentication response"
                )

            self._cached_cookie = cookie_str
            try:
                cache_path = self.settings.wqb_cookie_cache_path
                cache_path.parent.mkdir(parents=True, exist_ok=True)
                cache_path.write_text(cookie_str, encoding="utf-8")
                cache_path.chmod(0o600)
            except OSError as exc:
                logger.warning("Failed to write cookie cache file: %s", exc)

            return cookie_str

        if client is not None:
            return _do_login(client)

        with httpx.Client() as standalone_client:
            return _do_login(standalone_client)

    def get_cookie_header(
        self, *, force_refresh: bool = False, client: httpx.Client | None = None
    ) -> str:
        """Resolve the Cookie header from configured sources."""
        with self._lock:
            if self._cached_cookie and not force_refresh:
                return self._cached_cookie

        cookie_str = ""
        has_credentials = bool(
            self.settings.wqb_email
            and self.settings.wqb_password
            and self.settings.wqb_email.get_secret_value().strip()
            and self.settings.wqb_password.get_secret_value().strip()
        )

        if force_refresh and has_credentials:
            return self.login_with_credentials(client=client)

        # 1. Direct cookie string in settings
        if self.settings.wqb_cookie_string is not None:
            cookie_str = self.settings.wqb_cookie_string.get_secret_value().strip()

        # 2. Cookie file
        elif (
            self.settings.wqb_cookie_file is not None
            and self.settings.wqb_cookie_file.is_file()
        ):
            try:
                cookie_str = self.settings.wqb_cookie_file.read_text(
                    encoding="utf-8"
                ).strip()
            except OSError as exc:
                raise BrowserContractError(f"Cannot read cookie file: {exc}") from exc

        # 3. Cookie cache file
        elif (
            self.settings.wqb_cookie_cache_path is not None
            and self.settings.wqb_cookie_cache_path.is_file()
        ):
            try:
                cookie_str = self.settings.wqb_cookie_cache_path.read_text(
                    encoding="utf-8"
                ).strip()
            except OSError as exc:
                logger.warning("Cannot read cookie cache file: %s", exc)

        # 4. Credentials auto-login if configured and no cookie resolved
        elif has_credentials:
            return self.login_with_credentials(client=client)

        # 5. Seamless extraction from CDP if available
        if not cookie_str and self.settings.wqb_cdp_url:
            cookie_str = extract_cookies_from_cdp(self.settings.wqb_cdp_url)

        if not cookie_str:
            raise BrowserAuthenticationRequiredError(
                "No WorldQuant Brain cookie found "
                "(set WQB_EMAIL/WQB_PASSWORD or WQB_COOKIE_STRING)"
            )

        with self._lock:
            self._cached_cookie = cookie_str
        return cookie_str

    def validate_session(self, client: httpx.Client | None = None) -> dict[str, Any]:
        """Verify that the resolved session is currently authenticated with WQB API."""
        cookie_header = self.get_cookie_header(client=client)
        api_url = self.settings.wqb_api_base_url.rstrip("/") + "/authentication"
        headers = {
            "Cookie": cookie_header,
            "Accept": "application/json",
            "User-Agent": "WorldQuantBrainResearch/0.2",
        }

        def _do_check(http_client: httpx.Client) -> dict[str, Any]:
            resp = http_client.get(
                api_url,
                headers=headers,
                timeout=self.settings.wqb_request_timeout_seconds,
            )
            if resp.status_code in {401, 403}:
                raise BrowserAuthenticationRequiredError(
                    "WorldQuant Brain session is unauthenticated or expired"
                )
            if resp.status_code == 204:
                return {"status": "authenticated"}
            if resp.status_code != 200:
                raise BrowserContractError(
                    f"Authentication check failed with status {resp.status_code}"
                )
            try:
                data = resp.json()
                return data if isinstance(data, dict) else {}
            except Exception as exc:
                raise BrowserContractError(
                    "Invalid JSON from authentication endpoint"
                ) from exc

        if client is not None:
            return _do_check(client)

        with httpx.Client() as standalone_client:
            return _do_check(standalone_client)
