"""Unit tests for direct authenticated HTTP API adapter for WorldQuant BRAIN."""

from __future__ import annotations

import json
import time
from pathlib import Path
from threading import Barrier
from unittest.mock import MagicMock, patch

import httpx
import pytest
from pydantic import SecretStr

from brain_research.adapters.auth import BrainAuthSession
from brain_research.adapters.direct_api import BrainDirectApiAdapter
from brain_research.agents.browser_agent import BrowserAgent
from brain_research.application.contracts import (
    BrowserAuthenticationRequiredError,
    BrowserContractError,
    BrowserOperationTimeoutError,
)
from brain_research.application.tracing_core import LangfuseTracer
from brain_research.config import Settings
from brain_research.domain.models_core import ExecutionMode, ExternalOperationStatus
from brain_research.domain.models_execution import SimulationRequest
from brain_research.persistence.runtime import (
    DomainStateRepository,
    EmergencyStop,
    EmergencyStopError,
    PauseControl,
    QuotaExceededError,
    RunPausedError,
)
from brain_research.persistence.runtime_support import (
    create_runtime_engine,
    initialize_database,
)


def test_auth_session_resolves_cookie_string(tmp_path: Path):
    settings = Settings(
        wqb_cookie_string=SecretStr("auth_token=xyz123; session=abc"),
        emergency_stop_path=tmp_path / "stop",
    )
    auth = BrainAuthSession(settings)
    assert auth.get_cookie_header() == "auth_token=xyz123; session=abc"


def test_auth_session_missing_cookie_raises(tmp_path: Path):
    settings = Settings(
        _env_file=None,
        wqb_cookie_string=None,
        wqb_cookie_file=None,
        wqb_email=None,
        wqb_password=None,
        wqb_cdp_url=None,
        wqb_cookie_cache_path=tmp_path / "cache.txt",
        emergency_stop_path=tmp_path / "stop",
    )
    auth = BrainAuthSession(settings)
    with pytest.raises(BrowserAuthenticationRequiredError):
        auth.get_cookie_header()


def test_auth_session_validate_session(tmp_path: Path):
    def mock_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/authentication"):
            if "valid_token" in request.headers.get("Cookie", ""):
                return httpx.Response(200, json={"user": {"id": "user-1"}})
            return httpx.Response(401, json={"message": "unauthorized"})
        return httpx.Response(404)

    client = httpx.Client(transport=httpx.MockTransport(mock_handler))
    valid_settings = Settings(
        wqb_cookie_string=SecretStr("valid_token=1"),
        emergency_stop_path=tmp_path / "stop",
    )
    auth_valid = BrainAuthSession(valid_settings)
    res = auth_valid.validate_session(client)
    assert res.get("user", {}).get("id") == "user-1"

    invalid_settings = Settings(
        wqb_cookie_string=SecretStr("bad_token=0"),
        emergency_stop_path=tmp_path / "stop",
    )
    auth_invalid = BrainAuthSession(invalid_settings)
    with pytest.raises(BrowserAuthenticationRequiredError):
        auth_invalid.validate_session(client)


def test_direct_api_simulate_success_with_polling(tmp_path: Path):
    engine = create_runtime_engine(
        Settings(
            database_url=f"sqlite:///{tmp_path}/test.db",
            emergency_stop_path=tmp_path / "stop",
        )
    )
    initialize_database(engine)
    repository = DomainStateRepository(engine)

    def mock_handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST" and request.url.path.endswith("/simulations"):
            body = json.loads(request.content)
            assert body["type"] == "REGULAR"
            assert body["regular"] == "rank(close)"
            return httpx.Response(201, json={"id": "sim-999"})

        if request.method == "GET" and request.url.path.endswith(
            "/simulations/sim-999"
        ):
            return httpx.Response(
                200,
                json={
                    "id": "sim-999",
                    "status": "COMPLETE",
                    "alpha": "alpha-abc-123",
                },
            )

        if request.method == "GET" and request.url.path.endswith("/users/self/alphas"):
            return httpx.Response(
                200,
                json=[
                    {
                        "id": "alpha-abc-123",
                        "is": {
                            "sharpe": 1.75,
                            "fitness": 1.2,
                            "turnover": 0.3,
                            "grade": "EXCELLENT",
                            "checks": [{"name": "LOW_SHARPE", "result": "PASS"}],
                        },
                        "os": {
                            "sharpe": 1.50,
                            "fitness": 1.0,
                        },
                    }
                ],
            )
        return httpx.Response(404)

    client = httpx.Client(transport=httpx.MockTransport(mock_handler))
    settings = Settings(
        wqb_adapter_mode="direct_api",
        wqb_browser_automation_enabled=True,
        wqb_cookie_string=SecretStr("token=test"),
        wqb_simulation_poll_interval_seconds=0.01,
        wqb_simulation_poll_timeout_seconds=5.0,
        emergency_stop_path=tmp_path / "stop",
        pause_path=tmp_path / "pause",
        artifact_root=tmp_path / "artifacts",
    )
    adapter = BrainDirectApiAdapter(
        settings,
        simulation_store=repository,
        http_client=client,
    )

    result = adapter.simulate(
        SimulationRequest(
            operation_key="op-1",
            candidate_id="cand-1",
            expression="rank(close)",
            settings={"region": "USA", "universe": "TOP3000"},
        )
    )

    assert result.status == ExternalOperationStatus.SUCCEEDED
    assert result.execution_mode == ExecutionMode.REAL
    assert result.alpha_id == "alpha-abc-123"
    assert result.metrics["sharpe"] == 1.75
    assert result.metric_sets["train"]["sharpe"] == 1.75
    assert result.metric_sets["test"]["sharpe"] == 1.50
    assert result.quality_grade == "EXCELLENT"
    assert len(result.checks) == 1


def test_direct_api_simulation_does_not_emit_low_level_adapter_spans(tmp_path: Path):
    """Simulation details belong on the graph node, not one span per HTTP/poll step."""
    events: list[tuple[str, str]] = []

    class TrackingObservation:
        def __init__(self, name: str) -> None:
            self.name = name

        def update(self, **kwargs: object) -> None:
            if "output" in kwargs:
                events.append(("update", self.name))

    class TrackingContext:
        def __init__(self, name: str) -> None:
            self.name = name
            self.observation = TrackingObservation(name)

        def __enter__(self) -> TrackingObservation:
            events.append(("enter", self.name))
            return self.observation

        def __exit__(self, *_args: object) -> None:
            events.append(("exit", self.name))

    def mock_handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST" and request.url.path.endswith("/simulations"):
            return httpx.Response(201, json={"id": "sim-span"})
        if request.method == "GET" and request.url.path.endswith(
            "/simulations/sim-span"
        ):
            return httpx.Response(
                200,
                json={
                    "id": "sim-span",
                    "status": "ERROR",
                    "message": "invalid expression",
                },
            )
        return httpx.Response(404)

    client = httpx.Client(transport=httpx.MockTransport(mock_handler))
    settings = Settings(
        wqb_adapter_mode="direct_api",
        wqb_browser_automation_enabled=True,
        wqb_cookie_string=SecretStr("token=test"),
        wqb_simulation_poll_interval_seconds=0.01,
        emergency_stop_path=tmp_path / "stop",
        pause_path=tmp_path / "pause",
        artifact_root=tmp_path / "artifacts",
    )
    adapter = BrainDirectApiAdapter(settings, http_client=client)
    mock_langfuse = MagicMock()
    mock_langfuse.get_current_trace_id.return_value = "trace-submit-span"
    mock_langfuse.start_as_current_observation.side_effect = lambda **kwargs: (
        TrackingContext(str(kwargs["name"]))
    )

    with patch.object(LangfuseTracer, "get_client", return_value=mock_langfuse):
        result = adapter.simulate(
            SimulationRequest(
                operation_key="op-span",
                candidate_id="cand-span",
                expression="bad_syntax()",
                settings={"region": "USA", "universe": "TOP3000"},
            )
        )

    assert result.status == ExternalOperationStatus.FAILED
    low_level_events = [event for event in events if event[1].startswith("brain_api:")]
    assert low_level_events == []
    mock_langfuse.start_as_current_observation.assert_not_called()


def test_direct_api_simulate_failed_status(tmp_path: Path):
    def mock_handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST" and request.url.path.endswith("/simulations"):
            return httpx.Response(201, json={"id": "sim-err"})

        if request.method == "GET" and request.url.path.endswith(
            "/simulations/sim-err"
        ):
            return httpx.Response(
                200,
                json={
                    "id": "sim-err",
                    "status": "ERROR",
                    "message": "Invalid expression operand",
                },
            )
        return httpx.Response(404)

    client = httpx.Client(transport=httpx.MockTransport(mock_handler))
    settings = Settings(
        wqb_adapter_mode="direct_api",
        wqb_browser_automation_enabled=True,
        wqb_cookie_string=SecretStr("token=test"),
        wqb_simulation_poll_interval_seconds=0.01,
        emergency_stop_path=tmp_path / "stop",
        pause_path=tmp_path / "pause",
        artifact_root=tmp_path / "artifacts",
    )
    adapter = BrainDirectApiAdapter(settings, http_client=client)

    result = adapter.simulate(
        SimulationRequest(
            operation_key="op-2",
            candidate_id="cand-2",
            expression="bad_syntax()",
            settings={"region": "USA", "universe": "TOP3000"},
        )
    )

    assert result.status == ExternalOperationStatus.FAILED
    assert "Invalid expression operand" in (result.error_code or "")


def test_direct_api_simulate_rate_limited(tmp_path: Path):
    def mock_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(429, json={"message": "rate limit exceeded"})

    client = httpx.Client(transport=httpx.MockTransport(mock_handler))
    settings = Settings(
        wqb_adapter_mode="direct_api",
        wqb_browser_automation_enabled=True,
        wqb_cookie_string=SecretStr("token=test"),
        emergency_stop_path=tmp_path / "stop",
        pause_path=tmp_path / "pause",
        artifact_root=tmp_path / "artifacts",
    )
    adapter = BrainDirectApiAdapter(settings, http_client=client)

    with pytest.raises(QuotaExceededError):
        adapter.simulate(
            SimulationRequest(
                operation_key="op-3",
                candidate_id="cand-3",
                expression="rank(close)",
                settings={"region": "USA", "universe": "TOP3000"},
            )
        )


def test_direct_api_simulate_timeout(tmp_path: Path):
    def mock_handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            return httpx.Response(201, json={"id": "sim-slow"})
        return httpx.Response(200, json={"status": "RUNNING"})

    client = httpx.Client(transport=httpx.MockTransport(mock_handler))
    settings = Settings(
        wqb_adapter_mode="direct_api",
        wqb_browser_automation_enabled=True,
        wqb_cookie_string=SecretStr("token=test"),
        wqb_simulation_poll_interval_seconds=0.01,
        wqb_simulation_poll_timeout_seconds=0.05,
        emergency_stop_path=tmp_path / "stop",
        pause_path=tmp_path / "pause",
        artifact_root=tmp_path / "artifacts",
    )
    adapter = BrainDirectApiAdapter(settings, http_client=client)

    with pytest.raises(BrowserOperationTimeoutError):
        adapter.simulate(
            SimulationRequest(
                operation_key="op-4",
                candidate_id="cand-4",
                expression="rank(close)",
                settings={"region": "USA", "universe": "TOP3000"},
            )
        )


def test_direct_api_timeout_reconciles_pending_reservation(tmp_path: Path):
    def mock_handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST" and request.url.path.endswith("/simulations"):
            return httpx.Response(201, json={"id": "sim-pending-timeout"})
        return httpx.Response(200, json={"status": "RUNNING"})

    settings = Settings(
        database_url=f"sqlite:///{tmp_path}/timeout.db",
        wqb_adapter_mode="direct_api",
        wqb_browser_automation_enabled=True,
        wqb_cookie_string=SecretStr("token=test"),
        wqb_simulation_poll_interval_seconds=0.01,
        wqb_simulation_poll_timeout_seconds=0.05,
        emergency_stop_path=tmp_path / "stop",
        pause_path=tmp_path / "pause",
        artifact_root=tmp_path / "artifacts",
    )
    engine = create_runtime_engine(settings)
    initialize_database(engine)
    repository = DomainStateRepository(engine)
    client = httpx.Client(transport=httpx.MockTransport(mock_handler))
    adapter = BrainDirectApiAdapter(
        settings,
        simulation_store=repository,
        http_client=client,
    )

    with pytest.raises(BrowserOperationTimeoutError):
        adapter.simulate(
            SimulationRequest(
                operation_key="op-pending-timeout",
                candidate_id="cand-pending-timeout",
                expression="rank(close)",
                settings={"region": "USA", "universe": "TOP3000"},
            )
        )

    reconciled = repository.get_simulation("op-pending-timeout")
    assert reconciled is not None
    assert reconciled.status == ExternalOperationStatus.UNKNOWN_EXTERNAL_RESULT
    assert reconciled.external_id == "sim-pending-timeout"


def test_direct_api_simulation_bounds_http_request_timeout_to_poll_deadline(
    tmp_path: Path,
):
    def mock_handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST" and request.url.path.endswith("/simulations"):
            return httpx.Response(201, json={"id": "sim-bounded"})
        if request.method == "GET" and request.url.path.endswith(
            "/simulations/sim-bounded"
        ):
            return httpx.Response(200, json={"status": "COMPLETE"})
        return httpx.Response(404)

    underlying = httpx.Client(transport=httpx.MockTransport(mock_handler))
    client = MagicMock(wraps=underlying)
    settings = Settings(
        wqb_adapter_mode="direct_api",
        wqb_browser_automation_enabled=True,
        wqb_cookie_string=SecretStr("token=test"),
        wqb_request_timeout_seconds=300.0,
        wqb_simulation_poll_interval_seconds=0.01,
        wqb_simulation_poll_timeout_seconds=2.0,
        emergency_stop_path=tmp_path / "stop",
        pause_path=tmp_path / "pause",
        artifact_root=tmp_path / "artifacts",
    )
    adapter = BrainDirectApiAdapter(settings, http_client=client)

    result = adapter.simulate(
        SimulationRequest(
            operation_key="op-bounded-timeout",
            candidate_id="cand-bounded-timeout",
            expression="rank(close)",
            settings={"region": "USA", "universe": "TOP3000"},
        )
    )

    assert result.status == ExternalOperationStatus.SUCCEEDED
    request_timeouts = [
        call.kwargs["timeout"]
        for call in [*client.post.call_args_list, *client.get.call_args_list]
        if "timeout" in call.kwargs
    ]
    assert request_timeouts
    assert all(0 < timeout <= 2.0 for timeout in request_timeouts)


def test_auth_session_login_with_credentials_success(tmp_path: Path):
    cache_file = tmp_path / "wqb_cookie_cache.txt"

    def mock_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/authentication"):
            assert request.headers.get("Authorization") is not None
            return httpx.Response(
                201,
                json={"id": "user-100"},
                headers={"Set-Cookie": "t=jwt_secret_token_123; Path=/"},
            )
        return httpx.Response(404)

    client = httpx.Client(transport=httpx.MockTransport(mock_handler))
    settings = Settings(
        _env_file=None,
        wqb_email=SecretStr("testuser@worldquant.com"),
        wqb_password=SecretStr("supersecret123"),
        wqb_cookie_cache_path=cache_file,
        emergency_stop_path=tmp_path / "stop",
    )
    auth = BrainAuthSession(settings)
    cookie_str = auth.get_cookie_header(client=client)

    assert cookie_str == "t=jwt_secret_token_123"
    assert cache_file.exists()


# --- Round 3 Direct API Pagination & Auth/Quota Fail-Closed Contract Tests ---


def test_direct_api_pagination_target_on_page_2(tmp_path: Path):
    visited_urls: list[str] = []

    def mock_handler(request: httpx.Request) -> httpx.Response:
        visited_urls.append(request.url.raw_path.decode("utf-8"))
        path = request.url.path
        if path == "/alphas/alpha-page2-target":
            return httpx.Response(
                404, json={"message": "Not found via detail endpoint"}
            )

        if path == "/users/self/alphas":
            offset = int(request.url.params.get("offset", 0))
            limit = int(request.url.params.get("limit", 50))

            if offset == 0:
                # Page 1: 50 non-matching alphas
                records = [
                    {"id": f"alpha-p0-{i}", "is": {"sharpe": 1.0}} for i in range(limit)
                ]
                return httpx.Response(200, json={"count": 100, "results": records})
            elif offset == 50:
                # Page 2: Target alpha is present
                records = [
                    {"id": f"alpha-p1-{i}", "is": {"sharpe": 1.0}}
                    for i in range(limit - 1)
                ]
                records.append(
                    {
                        "id": "alpha-page2-target",
                        "is": {"sharpe": 1.85, "fitness": 1.4, "turnover": 0.2},
                        "os": {"sharpe": 1.5},
                    }
                )
                return httpx.Response(200, json={"count": 100, "results": records})

        return httpx.Response(404)

    client = httpx.Client(transport=httpx.MockTransport(mock_handler))
    settings = Settings(
        wqb_adapter_mode="direct_api",
        wqb_browser_automation_enabled=True,
        wqb_cookie_string=SecretStr("token=test"),
        emergency_stop_path=tmp_path / "stop",
        pause_path=tmp_path / "pause",
        artifact_root=tmp_path / "artifacts",
    )
    adapter = BrainDirectApiAdapter(settings, http_client=client)

    details = adapter._fetch_alpha_details(client, "alpha-page2-target")

    assert details is not None
    assert details["metrics"]["sharpe"] == 1.85
    assert "/alphas/alpha-page2-target" in visited_urls[0]
    assert "/users/self/alphas?limit=50&offset=0" in visited_urls[1]
    assert "/users/self/alphas?limit=50&offset=50" in visited_urls[2]


def test_direct_api_pagination_target_not_found_bounded_max_pages(tmp_path: Path):
    visited_offsets: list[int] = []

    def mock_handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/alphas/alpha-exhausted":
            return httpx.Response(404, json={"message": "Not found"})

        if path == "/users/self/alphas":
            offset = int(request.url.params.get("offset", 0))
            limit = int(request.url.params.get("limit", 50))
            visited_offsets.append(offset)
            # Always return 50 non-matching alphas
            records = [
                {"id": f"alpha-off{offset}-{i}", "is": {"sharpe": 1.0}}
                for i in range(limit)
            ]
            return httpx.Response(200, json={"count": 1000, "results": records})

        return httpx.Response(404)

    client = httpx.Client(transport=httpx.MockTransport(mock_handler))
    settings = Settings(
        wqb_adapter_mode="direct_api",
        wqb_browser_automation_enabled=True,
        wqb_cookie_string=SecretStr("token=test"),
        emergency_stop_path=tmp_path / "stop",
        pause_path=tmp_path / "pause",
        artifact_root=tmp_path / "artifacts",
    )
    adapter = BrainDirectApiAdapter(settings, http_client=client)

    details = adapter._fetch_alpha_details(client, "alpha-exhausted")

    assert details is None
    # Max pages capped at 10 (offsets 0, 50, 100, 150, 200, 250, 300, 350, 400, 450)
    assert len(visited_offsets) == 10
    assert visited_offsets == [0, 50, 100, 150, 200, 250, 300, 350, 400, 450]


def test_direct_api_auth_and_quota_errors_propagate_fail_closed(tmp_path: Path):
    # Test 1: Auth error propagates immediately without pagination fallback.
    auth_paths: list[str] = []

    def auth_err_handler(request: httpx.Request) -> httpx.Response:
        auth_paths.append(request.url.path)
        return httpx.Response(401, json={"message": "Unauthorized"})

    client_auth = httpx.Client(transport=httpx.MockTransport(auth_err_handler))
    settings = Settings(
        wqb_adapter_mode="direct_api",
        wqb_browser_automation_enabled=True,
        wqb_cookie_string=SecretStr("token=expired"),
        emergency_stop_path=tmp_path / "stop",
        pause_path=tmp_path / "pause",
        artifact_root=tmp_path / "artifacts",
    )
    adapter_auth = BrainDirectApiAdapter(settings, http_client=client_auth)

    with pytest.raises(BrowserAuthenticationRequiredError):
        adapter_auth._fetch_alpha_details(client_auth, "alpha-1")
    assert auth_paths[0] == "/alphas/alpha-1"
    assert "/users/self/alphas" not in auth_paths

    # Test 2: 404 on GET /alphas/{id} falls back to pagination, which returns 429 -> QuotaExceededError propagates
    def quota_err_handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/alphas/alpha-1":
            return httpx.Response(404, json={"message": "Not found"})
        if path == "/users/self/alphas":
            return httpx.Response(429, json={"message": "Rate limit exceeded"})
        return httpx.Response(404)

    client_quota = httpx.Client(transport=httpx.MockTransport(quota_err_handler))
    adapter_quota = BrainDirectApiAdapter(settings, http_client=client_quota)

    with pytest.raises(QuotaExceededError):
        adapter_quota._fetch_alpha_details(client_quota, "alpha-1")


def test_auth_session_login_with_credentials_failure(tmp_path: Path):
    def mock_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/authentication"):
            return httpx.Response(401, json={"message": "invalid credentials"})
        return httpx.Response(404)

    client = httpx.Client(transport=httpx.MockTransport(mock_handler))
    settings = Settings(
        wqb_email=SecretStr("baduser@worldquant.com"),
        wqb_password=SecretStr("wrongpassword"),
        emergency_stop_path=tmp_path / "stop",
    )
    auth = BrainAuthSession(settings)
    with pytest.raises(BrowserAuthenticationRequiredError):
        auth.login_with_credentials(client=client)


def test_direct_api_auto_renews_cookie_on_401(tmp_path: Path):
    simulation_calls = 0

    def mock_handler(request: httpx.Request) -> httpx.Response:
        nonlocal simulation_calls
        if request.method == "POST" and request.url.path.endswith("/simulations"):
            simulation_calls += 1
            if request.headers.get("Cookie") == "t=expired_token":
                return httpx.Response(401, json={"message": "Unauthorized"})
            if request.headers.get("Cookie") == "t=fresh_renewed_token":
                return httpx.Response(201, json={"id": "sim-renewed-1"})

        if request.method == "POST" and request.url.path.endswith("/authentication"):
            return httpx.Response(
                201,
                json={"id": "user-100"},
                headers={"Set-Cookie": "t=fresh_renewed_token; Path=/"},
            )

        if request.method == "GET" and request.url.path.endswith(
            "/simulations/sim-renewed-1"
        ):
            return httpx.Response(
                200,
                json={"id": "sim-renewed-1", "status": "COMPLETE", "alpha": "alpha-r1"},
            )

        if request.method == "GET" and request.url.path.endswith("/users/self/alphas"):
            return httpx.Response(
                200,
                json=[{"id": "alpha-r1", "is": {"sharpe": 2.1, "fitness": 1.5}}],
            )

        return httpx.Response(404)

    client = httpx.Client(transport=httpx.MockTransport(mock_handler))
    settings = Settings(
        wqb_adapter_mode="direct_api",
        wqb_browser_automation_enabled=True,
        wqb_email=SecretStr("user@worldquant.com"),
        wqb_password=SecretStr("pass123"),
        wqb_cookie_string=SecretStr("t=expired_token"),
        wqb_simulation_poll_interval_seconds=0.01,
        emergency_stop_path=tmp_path / "stop",
        pause_path=tmp_path / "pause",
        artifact_root=tmp_path / "artifacts",
    )
    adapter = BrainDirectApiAdapter(settings, http_client=client)

    result = adapter.simulate(
        SimulationRequest(
            operation_key="op-renew-1",
            candidate_id="cand-renew-1",
            expression="rank(close)",
            settings={"region": "USA", "universe": "TOP3000"},
        )
    )

    assert result.status == ExternalOperationStatus.SUCCEEDED
    assert simulation_calls == 2
    assert adapter.auth_session.get_cookie_header() == "t=fresh_renewed_token"


def test_settings_redacts_credentials():
    settings = Settings(
        wqb_email=SecretStr("secret@user.com"),
        wqb_password=SecretStr("supersecretpassword"),
        wqb_cookie_string=SecretStr("t=secretcookie"),
    )
    redacted_data = settings.redacted()
    assert redacted_data["wqb_email"] == "<redacted>"
    assert redacted_data["wqb_password"] == "<redacted>"
    assert redacted_data["wqb_cookie_string"] == "<redacted>"


def test_direct_api_read_catalog(tmp_path: Path):
    def mock_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/operators"):
            return httpx.Response(
                200,
                json=[
                    {"name": "rank", "minArgs": 1, "maxArgs": 1},
                    {"name": "ts_delta", "minArgs": 2, "maxArgs": 2},
                ],
            )
        if request.url.path.endswith("/data-fields"):
            return httpx.Response(
                200,
                json={
                    "count": 3,
                    "results": [
                        {
                            "id": name,
                            "description": f"{name} description",
                            "category": {"name": "Price Volume"},
                            "dataset": {"id": "price-volume", "name": "Price Volume"},
                            "type": "MATRIX",
                        }
                        for name in ("close", "volume", "returns")
                    ],
                },
            )
        return httpx.Response(404)

    client = httpx.Client(transport=httpx.MockTransport(mock_handler))
    settings = Settings(
        wqb_adapter_mode="direct_api",
        wqb_browser_automation_enabled=True,
        wqb_cookie_string=SecretStr("token=test"),
        emergency_stop_path=tmp_path / "stop",
        pause_path=tmp_path / "pause",
        artifact_root=tmp_path / "artifacts",
    )
    adapter = BrainDirectApiAdapter(settings, http_client=client)

    catalog = adapter.read_catalog()
    assert len(catalog.operators) == 2
    assert len(catalog.fields) == 3
    assert {f.name for f in catalog.fields} == {"close", "volume", "returns"}


def test_direct_api_disabled_by_policy(tmp_path: Path):
    settings = Settings(
        wqb_adapter_mode="direct_api",
        wqb_browser_automation_enabled=False,
        wqb_autonomous_submit_enabled=False,
        emergency_stop_path=tmp_path / "stop",
        pause_path=tmp_path / "pause",
        artifact_root=tmp_path / "artifacts",
    )
    adapter = BrainDirectApiAdapter(settings)
    with pytest.raises(BrowserContractError):
        adapter.simulate(
            SimulationRequest(
                operation_key="op-off",
                candidate_id="cand-off",
                expression="rank(close)",
                settings={"region": "USA", "universe": "TOP3000"},
            )
        )


def test_direct_api_polling_rechecks_emergency_stop(tmp_path: Path):
    get_calls = 0

    def mock_handler(request: httpx.Request) -> httpx.Response:
        nonlocal get_calls
        if request.method == "POST" and request.url.path.endswith("/simulations"):
            return httpx.Response(201, json={"id": "sim-stop"})
        if request.method == "GET" and request.url.path.endswith(
            "/simulations/sim-stop"
        ):
            get_calls += 1
            if get_calls == 1:
                stop.set()
                return httpx.Response(200, json={"id": "sim-stop", "status": "RUNNING"})
            return httpx.Response(
                200, json={"id": "sim-stop", "status": "COMPLETE", "alpha": "alpha-1"}
            )
        return httpx.Response(404)

    client = httpx.Client(transport=httpx.MockTransport(mock_handler))
    stop = EmergencyStop(tmp_path / "stop")
    settings = Settings(
        wqb_adapter_mode="direct_api",
        wqb_browser_automation_enabled=True,
        wqb_cookie_string=SecretStr("token=test"),
        wqb_simulation_poll_interval_seconds=0.01,
        emergency_stop_path=tmp_path / "stop",
        pause_path=tmp_path / "pause",
        artifact_root=tmp_path / "artifacts",
    )
    adapter = BrainDirectApiAdapter(settings, http_client=client, emergency_stop=stop)

    with pytest.raises(EmergencyStopError):
        adapter.simulate(
            SimulationRequest(
                operation_key="op-stop",
                candidate_id="cand-stop",
                expression="rank(close)",
                settings={"region": "USA", "universe": "TOP3000"},
            )
        )

    assert get_calls == 1


def test_direct_api_polling_rechecks_pause_control(tmp_path: Path):
    get_calls = 0

    def mock_handler(request: httpx.Request) -> httpx.Response:
        nonlocal get_calls
        if request.method == "POST" and request.url.path.endswith("/simulations"):
            return httpx.Response(201, json={"id": "sim-pause"})
        if request.method == "GET" and request.url.path.endswith(
            "/simulations/sim-pause"
        ):
            get_calls += 1
            if get_calls == 1:
                pause.set()
                return httpx.Response(
                    200, json={"id": "sim-pause", "status": "RUNNING"}
                )
            return httpx.Response(
                200, json={"id": "sim-pause", "status": "COMPLETE", "alpha": "alpha-1"}
            )
        return httpx.Response(404)

    client = httpx.Client(transport=httpx.MockTransport(mock_handler))
    pause = PauseControl(tmp_path / "pause")
    settings = Settings(
        wqb_adapter_mode="direct_api",
        wqb_browser_automation_enabled=True,
        wqb_cookie_string=SecretStr("token=test"),
        wqb_simulation_poll_interval_seconds=0.01,
        emergency_stop_path=tmp_path / "stop",
        pause_path=tmp_path / "pause",
        artifact_root=tmp_path / "artifacts",
    )
    adapter = BrainDirectApiAdapter(settings, http_client=client, pause_control=pause)

    with pytest.raises(RunPausedError):
        adapter.simulate(
            SimulationRequest(
                operation_key="op-pause",
                candidate_id="cand-pause",
                expression="rank(close)",
                settings={"region": "USA", "universe": "TOP3000"},
            )
        )

    assert get_calls == 1


def test_direct_api_polling_renews_lease(tmp_path: Path):
    get_calls = 0
    renew_calls = 0

    def mock_handler(request: httpx.Request) -> httpx.Response:
        nonlocal get_calls
        if request.method == "POST" and request.url.path.endswith("/simulations"):
            return httpx.Response(201, json={"id": "sim-lease"})
        if request.method == "GET" and request.url.path.endswith(
            "/simulations/sim-lease"
        ):
            get_calls += 1
            if get_calls == 1:
                return httpx.Response(
                    200, json={"id": "sim-lease", "status": "RUNNING"}
                )
            return httpx.Response(
                200,
                json={"id": "sim-lease", "status": "COMPLETE", "alpha": "alpha-lease"},
            )
        if request.method == "GET" and request.url.path.endswith("/users/self/alphas"):
            return httpx.Response(
                200,
                json=[{"id": "alpha-lease", "is": {"sharpe": 1.8, "fitness": 1.3}}],
            )
        return httpx.Response(404)

    def fake_renewer():
        nonlocal renew_calls
        renew_calls += 1

    client = httpx.Client(transport=httpx.MockTransport(mock_handler))
    settings = Settings(
        wqb_adapter_mode="direct_api",
        wqb_browser_automation_enabled=True,
        wqb_cookie_string=SecretStr("token=test"),
        wqb_simulation_poll_interval_seconds=0.01,
        emergency_stop_path=tmp_path / "stop",
        pause_path=tmp_path / "pause",
        artifact_root=tmp_path / "artifacts",
    )
    adapter = BrainDirectApiAdapter(
        settings, http_client=client, lease_renewer=fake_renewer
    )

    result = adapter.simulate(
        SimulationRequest(
            operation_key="op-lease",
            candidate_id="cand-lease",
            expression="rank(close)",
            settings={"region": "USA", "universe": "TOP3000"},
        )
    )

    assert result.status == ExternalOperationStatus.SUCCEEDED
    assert get_calls == 2
    assert renew_calls == 2


def test_direct_api_polling_stops_if_lease_lost(tmp_path: Path):
    get_calls = 0
    renew_calls = 0

    def mock_handler(request: httpx.Request) -> httpx.Response:
        nonlocal get_calls
        if request.method == "POST" and request.url.path.endswith("/simulations"):
            return httpx.Response(201, json={"id": "sim-lost"})
        if request.method == "GET" and request.url.path.endswith(
            "/simulations/sim-lost"
        ):
            get_calls += 1
            return httpx.Response(200, json={"id": "sim-lost", "status": "RUNNING"})
        return httpx.Response(404)

    def failing_renewer():
        nonlocal renew_calls
        renew_calls += 1
        if get_calls >= 1:
            raise BrowserContractError("run lease lost for run-123")

    client = httpx.Client(transport=httpx.MockTransport(mock_handler))
    settings = Settings(
        wqb_adapter_mode="direct_api",
        wqb_browser_automation_enabled=True,
        wqb_cookie_string=SecretStr("token=test"),
        wqb_simulation_poll_interval_seconds=0.01,
        emergency_stop_path=tmp_path / "stop",
        pause_path=tmp_path / "pause",
        artifact_root=tmp_path / "artifacts",
    )
    adapter = BrainDirectApiAdapter(
        settings, http_client=client, lease_renewer=failing_renewer
    )

    with pytest.raises(BrowserContractError, match="run lease lost"):
        adapter.simulate(
            SimulationRequest(
                operation_key="op-lost",
                candidate_id="cand-lost",
                expression="rank(close)",
                settings={"region": "USA", "universe": "TOP3000"},
            )
        )

    assert get_calls == 1
    assert renew_calls == 2


def test_direct_api_polling_maps_ordinary_contract_error_to_failed(tmp_path: Path):
    get_calls = 0

    def mock_handler(request: httpx.Request) -> httpx.Response:
        nonlocal get_calls
        if request.method == "POST" and request.url.path.endswith("/simulations"):
            return httpx.Response(201, json={"id": "sim-contract-error"})
        if request.method == "GET" and request.url.path.endswith(
            "/simulations/sim-contract-error"
        ):
            get_calls += 1
            return httpx.Response(
                200, json={"id": "sim-contract-error", "status": "RUNNING"}
            )
        return httpx.Response(404)

    def failing_renewer():
        if get_calls >= 1:
            raise BrowserContractError("polling contract validation failed")

    client = httpx.Client(transport=httpx.MockTransport(mock_handler))
    settings = Settings(
        wqb_adapter_mode="direct_api",
        wqb_browser_automation_enabled=True,
        wqb_cookie_string=SecretStr("token=test"),
        wqb_simulation_poll_interval_seconds=0.01,
        emergency_stop_path=tmp_path / "stop",
        pause_path=tmp_path / "pause",
        artifact_root=tmp_path / "artifacts",
    )
    adapter = BrainDirectApiAdapter(
        settings, http_client=client, lease_renewer=failing_renewer
    )

    result = adapter.simulate(
        SimulationRequest(
            operation_key="op-contract-error",
            candidate_id="cand-contract-error",
            expression="rank(close)",
            settings={"region": "USA", "universe": "TOP3000"},
        )
    )

    assert result.status == ExternalOperationStatus.FAILED
    assert "polling contract validation failed" in (result.error_code or "")
    assert get_calls == 1


def test_direct_api_simulate_batch_propagates_lease_loss_without_extra_poll(
    tmp_path: Path,
):
    initial_renewal_barrier = Barrier(2)
    poll_barrier = Barrier(2)
    renew_calls = 0
    poll_counts: dict[str, int] = {}

    def mock_handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST" and request.url.path.endswith("/simulations"):
            expression = json.loads(request.content)["regular"]
            simulation_id = {
                "rank(close)": "sim-batch-lost-1",
                "rank(volume)": "sim-batch-lost-2",
            }[expression]
            return httpx.Response(201, json={"id": simulation_id})
        if request.method == "GET" and "/simulations/" in request.url.path:
            simulation_id = request.url.path.rsplit("/", 1)[-1]
            poll_counts[simulation_id] = poll_counts.get(simulation_id, 0) + 1
            poll_barrier.wait(timeout=1)
            return httpx.Response(
                200,
                json={"id": simulation_id, "status": "RUNNING"},
            )
        return httpx.Response(404)

    def failing_renewer():
        nonlocal renew_calls
        renew_calls += 1
        if renew_calls <= 2:
            initial_renewal_barrier.wait(timeout=1)
            return
        if poll_counts:
            raise BrowserContractError("run lease lost for run-batch-123")

    client = httpx.Client(transport=httpx.MockTransport(mock_handler))
    settings = Settings(
        wqb_adapter_mode="direct_api",
        wqb_browser_automation_enabled=True,
        wqb_cookie_string=SecretStr("token=test"),
        wqb_simulation_poll_interval_seconds=0.01,
        emergency_stop_path=tmp_path / "stop",
        pause_path=tmp_path / "pause",
        artifact_root=tmp_path / "artifacts",
    )
    adapter = BrainDirectApiAdapter(
        settings, http_client=client, lease_renewer=failing_renewer
    )

    with pytest.raises(BrowserContractError, match="run lease lost"):
        adapter.simulate_batch(
            [
                SimulationRequest(
                    operation_key="op-batch-lost-1",
                    candidate_id="cand-batch-lost-1",
                    expression="rank(close)",
                    settings={"region": "USA", "universe": "TOP3000"},
                ),
                SimulationRequest(
                    operation_key="op-batch-lost-2",
                    candidate_id="cand-batch-lost-2",
                    expression="rank(volume)",
                    settings={"region": "USA", "universe": "TOP3000"},
                ),
            ],
            max_concurrency=2,
        )

    assert poll_counts == {
        "sim-batch-lost-1": 1,
        "sim-batch-lost-2": 1,
    }


def test_direct_api_simulate_batch_success(tmp_path: Path):
    sim_posted: list[str] = []

    def mock_handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST" and request.url.path.endswith("/simulations"):
            body = json.loads(request.content)
            expr = body.get("regular", "")
            if "cand-1" in expr or expr == "rank(close)":
                sim_id = "sim-batch-1"
            elif "cand-2" in expr or expr == "ts_mean(close, 10)":
                sim_id = "sim-batch-2"
            else:
                sim_id = "sim-batch-3"
            sim_posted.append(sim_id)
            return httpx.Response(201, json={"id": sim_id})

        if request.method == "GET" and "/simulations/sim-batch-" in request.url.path:
            sim_id = request.url.path.split("/")[-1]
            return httpx.Response(
                200,
                json={
                    "id": sim_id,
                    "status": "COMPLETE",
                    "alpha": f"alpha-{sim_id}",
                },
            )

        if request.method == "GET" and request.url.path.endswith("/users/self/alphas"):
            return httpx.Response(
                200,
                json=[
                    {
                        "id": "alpha-sim-batch-1",
                        "is": {"sharpe": 1.8, "fitness": 1.2},
                    },
                    {
                        "id": "alpha-sim-batch-2",
                        "is": {"sharpe": 2.1, "fitness": 1.5},
                    },
                    {
                        "id": "alpha-sim-batch-3",
                        "is": {"sharpe": 1.5, "fitness": 0.9},
                    },
                ],
            )
        return httpx.Response(404)

    client = httpx.Client(transport=httpx.MockTransport(mock_handler))
    settings = Settings(
        wqb_adapter_mode="direct_api",
        wqb_browser_automation_enabled=True,
        wqb_cookie_string=SecretStr("token=test"),
        wqb_simulation_poll_interval_seconds=0.01,
        wqb_simulation_poll_timeout_seconds=5.0,
        wqb_max_concurrent_simulations=3,
        emergency_stop_path=tmp_path / "stop",
        pause_path=tmp_path / "pause",
        artifact_root=tmp_path / "artifacts",
    )
    adapter = BrainDirectApiAdapter(settings, http_client=client)

    requests = [
        SimulationRequest(
            operation_key=f"op-b{i}",
            candidate_id=f"cand-{i}",
            expression=expr,
            settings={"region": "USA", "universe": "TOP3000"},
        )
        for i, expr in enumerate(
            ["rank(close)", "ts_mean(close, 10)", "ts_zscore(close, 20)"], start=1
        )
    ]

    results = adapter.simulate_batch(requests)

    assert len(results) == 3
    assert [r.candidate_id for r in results] == ["cand-1", "cand-2", "cand-3"]
    assert all(r.status == ExternalOperationStatus.SUCCEEDED for r in results)
    assert results[0].metrics["sharpe"] == 1.8
    assert results[1].metrics["sharpe"] == 2.1
    assert results[2].metrics["sharpe"] == 1.5


def test_direct_api_simulate_batch_empty_and_single(tmp_path: Path):
    settings = Settings(
        wqb_adapter_mode="direct_api",
        wqb_browser_automation_enabled=True,
        wqb_cookie_string=SecretStr("token=test"),
        emergency_stop_path=tmp_path / "stop",
        pause_path=tmp_path / "pause",
        artifact_root=tmp_path / "artifacts",
    )
    adapter = BrainDirectApiAdapter(settings)
    assert adapter.simulate_batch([]) == []


def test_browser_agent_simulate_batch_delegation(tmp_path: Path):
    def mock_handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST" and request.url.path.endswith("/simulations"):
            return httpx.Response(201, json={"id": "sim-agent-1"})
        if request.method == "GET" and request.url.path.endswith(
            "/simulations/sim-agent-1"
        ):
            return httpx.Response(
                200,
                json={
                    "id": "sim-agent-1",
                    "status": "COMPLETE",
                    "alpha": "alpha-agent-1",
                },
            )
        if request.method == "GET" and request.url.path.endswith("/users/self/alphas"):
            return httpx.Response(
                200,
                json=[{"id": "alpha-agent-1", "is": {"sharpe": 2.0}}],
            )
        return httpx.Response(404)

    client = httpx.Client(transport=httpx.MockTransport(mock_handler))
    settings = Settings(
        wqb_adapter_mode="direct_api",
        wqb_browser_automation_enabled=True,
        wqb_cookie_string=SecretStr("token=test"),
        wqb_simulation_poll_interval_seconds=0.01,
        emergency_stop_path=tmp_path / "stop",
        pause_path=tmp_path / "pause",
        artifact_root=tmp_path / "artifacts",
    )
    direct_adapter = BrainDirectApiAdapter(settings, http_client=client)
    agent = BrowserAgent(direct_adapter)

    requests = [
        SimulationRequest(
            operation_key="op-agent-1",
            candidate_id="cand-agent-1",
            expression="rank(close)",
            settings={"region": "USA", "universe": "TOP3000"},
        )
    ]
    results = agent.simulate_batch(requests)
    assert len(results) == 1
    assert results[0].candidate_id == "cand-agent-1"
    assert results[0].status == ExternalOperationStatus.SUCCEEDED


def test_direct_api_adaptive_polling_backoff(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    poll_calls = 0
    sleeps: list[float] = []

    def mock_sleep(seconds: float) -> None:
        sleeps.append(seconds)

    monkeypatch.setattr(time, "sleep", mock_sleep)

    def mock_handler(request: httpx.Request) -> httpx.Response:
        nonlocal poll_calls
        if request.method == "POST" and request.url.path.endswith("/simulations"):
            return httpx.Response(201, json={"id": "sim-adaptive"})
        if request.method == "GET" and request.url.path.endswith(
            "/simulations/sim-adaptive"
        ):
            poll_calls += 1
            if poll_calls < 6:
                return httpx.Response(
                    200, json={"id": "sim-adaptive", "status": "RUNNING"}
                )
            return httpx.Response(
                200,
                json={
                    "id": "sim-adaptive",
                    "status": "COMPLETE",
                    "alpha": "alpha-adapt",
                },
            )
        if request.method == "GET" and request.url.path.endswith("/users/self/alphas"):
            return httpx.Response(
                200,
                json=[{"id": "alpha-adapt", "is": {"sharpe": 2.0, "fitness": 1.5}}],
            )
        return httpx.Response(404)

    client = httpx.Client(transport=httpx.MockTransport(mock_handler))
    settings = Settings(
        wqb_adapter_mode="direct_api",
        wqb_browser_automation_enabled=True,
        wqb_cookie_string=SecretStr("token=test"),
        wqb_simulation_poll_interval_seconds=3.0,
        wqb_simulation_poll_timeout_seconds=60.0,
        emergency_stop_path=tmp_path / "stop",
        pause_path=tmp_path / "pause",
        artifact_root=tmp_path / "artifacts",
    )
    adapter = BrainDirectApiAdapter(settings, http_client=client)

    result = adapter.simulate(
        SimulationRequest(
            operation_key="op-adapt",
            candidate_id="cand-adapt",
            expression="rank(close)",
            settings={"region": "USA", "universe": "TOP3000"},
        )
    )

    assert result.status == ExternalOperationStatus.SUCCEEDED
    assert poll_calls == 6
    assert sleeps == [1.0, 1.5, 2.25, 3.375, 5.0]


def test_normalize_settings_preserves_explicit_region_and_universe():
    from brain_research.adapters.direct_api import (
        DEFAULT_WQB_SETTINGS,
        _normalize_settings,
    )

    # Default settings when input is None
    default_res = _normalize_settings(None)
    assert default_res["region"] == DEFAULT_WQB_SETTINGS["region"]
    assert default_res["universe"] == DEFAULT_WQB_SETTINGS["universe"]

    # Preserves explicit EUR and TOP1200
    eur_res = _normalize_settings(
        {"region": "EUR", "universe": "TOP1200", "delay": "1", "decay": "10"}
    )
    assert eur_res["region"] == "EUR"
    assert eur_res["universe"] == "TOP1200"
    assert eur_res["delay"] == 1
    assert eur_res["decay"] == 10

    # Preserves explicit ASI and TOP1000
    asi_res = _normalize_settings({"region": "ASI", "universe": "TOP1000"})
    assert asi_res["region"] == "ASI"
    assert asi_res["universe"] == "TOP1000"
    assert asi_res["instrumentType"] == "EQUITY"


def test_normalize_settings_with_custom_app_settings():
    from brain_research.adapters.direct_api import _normalize_settings
    from brain_research.config import Settings

    custom_settings = Settings(
        wqb_default_truncation=0.05,
        wqb_default_pasteurization="OFF",
        wqb_default_unit_handling="NONE",
        wqb_default_nan_handling="ON",
        wqb_default_max_trade="ON",
        wqb_default_max_position="ON",
    )
    res = _normalize_settings(None, app_settings=custom_settings)
    assert res["truncation"] == 0.05
    assert res["pasteurization"] == "OFF"
    assert res["unitHandling"] == "NONE"
    assert res["nanHandling"] == "ON"
    assert res["maxTrade"] == "ON"
    assert res["maxPosition"] == "ON"


def test_adapter_uses_custom_settings_defaults(tmp_path):
    from brain_research.adapters.direct_api import BrainDirectApiAdapter
    from brain_research.config import Settings

    settings = Settings(
        wqb_submit_delay_seconds=15.0,
        wqb_reconciliation_max_pages=5,
        wqb_reconciliation_page_size=20,
        emergency_stop_path=tmp_path / "stop",
        pause_path=tmp_path / "pause",
        artifact_root=tmp_path / "artifacts",
    )
    adapter = BrainDirectApiAdapter(settings)
    assert adapter.submit_delay_seconds == 15.0


def test_direct_api_http_429_retry_preserves_pending_reservation(tmp_path: Path):
    db_path = tmp_path / "test_429_retry.sqlite"
    settings = Settings(
        database_url=f"sqlite:///{db_path}",
        wqb_api_base_url="https://api.worldquantbrain.com",
        wqb_cookie_string=SecretStr("mock_cookie=1"),
        wqb_browser_automation_enabled=True,
        wqb_simulation_poll_interval_seconds=0.01,
        wqb_simulation_poll_timeout_seconds=5.0,
    )
    engine = create_runtime_engine(settings)
    initialize_database(engine)
    repo = DomainStateRepository(engine)

    post_count = 0

    def mock_handler(request: httpx.Request) -> httpx.Response:
        nonlocal post_count
        if request.method == "POST" and request.url.path.endswith("/simulations"):
            post_count += 1
            if post_count == 1:
                return httpx.Response(
                    429, json={"message": "Too Many Requests - rate limit"}
                )
            return httpx.Response(
                201,
                headers={"Location": "/simulations/sim-retry-123"},
                json={"id": "sim-retry-123"},
            )
        if request.method == "GET" and "/simulations/sim-retry-123" in request.url.path:
            return httpx.Response(
                200,
                json={
                    "status": "COMPLETED",
                    "alpha": "alpha-retry-999",
                    "metrics": {"sharpe": 1.5},
                },
            )
        if request.method == "GET":
            return httpx.Response(
                200,
                json={
                    "id": "alpha-retry-999",
                    "is": {"sharpe": 1.5},
                    "results": [{"id": "alpha-retry-999"}],
                },
            )
        return httpx.Response(404)

    adapter = BrainDirectApiAdapter(
        settings=settings,
        auth_session=BrainAuthSession(settings),
        http_client=httpx.Client(transport=httpx.MockTransport(mock_handler)),
        simulation_store=repo,
    )

    req = SimulationRequest(
        operation_key="run-429:iter-1:cand-retry-123",
        candidate_id="cand-retry-123",
        expression="rank(close)",
        settings={"universe": "TOP3000"},
    )

    try:
        adapter.simulate(req)
    except QuotaExceededError:
        pass

    pending_rec = repo.get_simulation(req.operation_key)
    assert pending_rec is not None
    assert pending_rec.status in (
        ExternalOperationStatus.PENDING,
        ExternalOperationStatus.SUCCEEDED,
    )

    res = adapter.simulate(req)
    assert res.status == ExternalOperationStatus.SUCCEEDED
    assert res.alpha_id == "alpha-retry-999"

    final_rec = repo.get_simulation(req.operation_key)
    assert final_rec is not None
    assert final_rec.status == ExternalOperationStatus.SUCCEEDED
