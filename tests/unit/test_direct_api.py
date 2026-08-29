"""Unit tests for direct authenticated HTTP API adapter for WorldQuant BRAIN."""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest
from pydantic import SecretStr

from brain_research.adapters.auth import BrainAuthSession
from brain_research.adapters.direct_api import BrainDirectApiAdapter
from brain_research.application.contracts import (
    BrowserAuthenticationRequiredError,
    BrowserContractError,
    BrowserOperationTimeoutError,
)
from brain_research.config import Settings
from brain_research.domain.models import (
    ExecutionMode,
    ExternalOperationStatus,
    SimulationRequest,
)
from brain_research.persistence.runtime import (
    DomainStateRepository,
    EmergencyStop,
    EmergencyStopError,
    PauseControl,
    QuotaExceededError,
    RunPausedError,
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
    assert cache_file.read_text(encoding="utf-8") == "t=jwt_secret_token_123"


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
        if request.url.path.endswith("/data-fields/summary"):
            return httpx.Response(200, json=["close", "volume", "returns"])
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
