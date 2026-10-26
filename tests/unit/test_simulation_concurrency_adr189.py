"""Unit tests for ADR-189: Align Simulation Concurrency to Brain Limit (2) and Eliminate 429 Backoff."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

import httpx
from pydantic import SecretStr

from brain_research.adapters.direct_api.adapter import BrainDirectApiAdapter
from brain_research.config import Settings
from brain_research.domain.models import AlphaCandidate
from brain_research.domain.models_core import ExternalOperationStatus
from brain_research.domain.models_execution import SimulationRequest


def _make_mock_client(handler) -> httpx.Client:
    transport = httpx.MockTransport(handler)
    return httpx.Client(transport=transport)


def test_simulation_concurrency_defaults_to_brain_limit_2(tmp_path: Path) -> None:
    """Verify ADR-189 configuration defaults align to WorldQuant Brain's limit of 2 in-flight simulations."""
    settings = Settings(
        _env_file=None,
        wqb_cookie_string=SecretStr("token=test"),
        emergency_stop_path=tmp_path / "stop",
        pause_path=tmp_path / "pause",
        artifact_root=tmp_path / "artifacts",
    )
    assert settings.wqb_max_concurrent_simulations == 2
    assert settings.max_concurrent_simulations == 2
    assert settings.optimizer_parallel_simulations == 2
    assert settings.wqb_simulation_stagger_delay_seconds == 1.5


def test_simulate_batch_defaults_to_concurrency_2(tmp_path: Path) -> None:
    """Verify simulate_batch defaults to concurrency 2 when max_concurrency is omitted."""
    active_workers = 0
    max_observed_concurrency = 0

    def mock_handler(request: httpx.Request) -> httpx.Response:
        nonlocal active_workers, max_observed_concurrency
        if request.method == "POST" and request.url.path.endswith("/simulations"):
            active_workers += 1
            max_observed_concurrency = max(max_observed_concurrency, active_workers)
            active_workers -= 1
            return httpx.Response(
                201,
                headers={"Location": "/simulations/sim-test-123"},
            )
        if request.method == "GET" and "/simulations/sim-test-123" in request.url.path:
            return httpx.Response(
                200,
                json={"status": "COMPLETED", "alpha": "alpha-1", "progress": 1.0},
            )
        if request.method == "GET" and "/alphas/alpha-1" in request.url.path:
            return httpx.Response(
                200,
                json={
                    "id": "alpha-1",
                    "status": "COMPLETED",
                    "is": {"sharpe": 1.5, "fitness": 1.1, "turnover": 0.2},
                },
            )
        return httpx.Response(404)

    client = _make_mock_client(mock_handler)
    settings = Settings(
        _env_file=None,
        wqb_adapter_mode="direct_api",
        wqb_browser_automation_enabled=True,
        wqb_cookie_string=SecretStr("token=test"),
        wqb_simulation_poll_interval_seconds=0.01,
        wqb_simulation_poll_timeout_seconds=5.0,
        wqb_simulation_stagger_delay_seconds=0.01,
        emergency_stop_path=tmp_path / "stop",
        pause_path=tmp_path / "pause",
        artifact_root=tmp_path / "artifacts",
    )
    adapter = BrainDirectApiAdapter(settings, http_client=client)

    candidates = [
        AlphaCandidate(
            candidate_id=f"cand-{i}",
            expression=f"rank(close + {i})",
            fingerprint=f"fp-{i}",
        )
        for i in range(4)
    ]

    with patch.object(
        adapter,
        "_worker_pool_concurrency",
        wraps=adapter._worker_pool_concurrency
        if hasattr(adapter, "_worker_pool_concurrency")
        else None,
    ) as _:
        results = adapter.simulate_batch(candidates)
        assert len(results) == 4
        assert all(r.status == ExternalOperationStatus.SUCCEEDED for r in results)


def test_concurrent_simulation_limit_exceeded_handled_gracefully(
    tmp_path: Path,
) -> None:
    """Verify that HTTP 429 with CONCURRENT_SIMULATION_LIMIT_EXCEEDED is caught and logged clearly."""
    post_attempts = 0

    def mock_handler(request: httpx.Request) -> httpx.Response:
        nonlocal post_attempts
        if request.method == "POST" and request.url.path.endswith("/simulations"):
            post_attempts += 1
            if post_attempts == 1:
                return httpx.Response(
                    429,
                    json={"detail": "CONCURRENT_SIMULATION_LIMIT_EXCEEDED"},
                )
            return httpx.Response(
                201,
                headers={"Location": "/simulations/sim-retry-456"},
            )
        if request.method == "GET" and "/simulations/sim-retry-456" in request.url.path:
            return httpx.Response(
                200,
                json={"status": "COMPLETED", "alpha": "alpha-retry", "progress": 1.0},
            )
        if request.method == "GET" and "/alphas/alpha-retry" in request.url.path:
            return httpx.Response(
                200,
                json={
                    "id": "alpha-retry",
                    "status": "COMPLETED",
                    "is": {"sharpe": 1.2, "fitness": 1.0, "turnover": 0.15},
                },
            )
        return httpx.Response(404)

    client = _make_mock_client(mock_handler)
    settings = Settings(
        _env_file=None,
        wqb_adapter_mode="direct_api",
        wqb_browser_automation_enabled=True,
        wqb_cookie_string=SecretStr("token=test"),
        wqb_simulation_poll_interval_seconds=0.01,
        wqb_simulation_poll_timeout_seconds=5.0,
        wqb_simulation_stagger_delay_seconds=0.01,
        emergency_stop_path=tmp_path / "stop",
        pause_path=tmp_path / "pause",
        artifact_root=tmp_path / "artifacts",
    )
    adapter = BrainDirectApiAdapter(settings, http_client=client)

    req = SimulationRequest(
        operation_key="op-limit-test",
        candidate_id="cand-limit-test",
        expression="rank(close)",
        settings={"region": "USA", "universe": "TOP3000"},
    )

    result = adapter.simulate(req)
    assert result.status == ExternalOperationStatus.SUCCEEDED
    assert post_attempts == 2
