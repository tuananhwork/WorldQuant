"""Unit tests for AST Fingerprint Simulation Cache and Exponential Backoff Polling."""

from __future__ import annotations

import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

import httpx
import pytest
from pydantic import SecretStr

from brain_research.adapters.direct_api import BrainDirectApiAdapter
from brain_research.agents.browser_agent import BrowserAgent
from brain_research.application.tracing_core import LangfuseTracer
from brain_research.config import Settings
from brain_research.domain.models_core import ExecutionMode, ExternalOperationStatus
from brain_research.domain.models_execution import SimulationRequest, SimulationResult
from brain_research.persistence.runtime import QuotaGuard
from brain_research.persistence.runtime_support import (
    create_runtime_engine,
    initialize_database,
)
from brain_research.persistence.simulation_cache import (
    SimulationCache,
    compute_ast_fingerprint,
    compute_settings_hash,
)


def test_ast_fingerprint_computation():
    fp1 = compute_ast_fingerprint("rank( close )")
    fp2 = compute_ast_fingerprint("rank(close)")
    fp3 = compute_ast_fingerprint("ts_rank( close, 10.0 )")
    fp4 = compute_ast_fingerprint("ts_rank(close, 10)")
    fp_diff = compute_ast_fingerprint("rank(open)")

    assert fp1 == fp2
    assert fp3 == fp4
    assert fp1 != fp_diff
    assert fp1 != ""


def test_settings_hash_computation():
    settings = Settings()
    h1 = compute_settings_hash({"region": "USA", "decay": "6"}, app_settings=settings)
    h2 = compute_settings_hash({"region": "USA", "decay": 6}, app_settings=settings)
    h3 = compute_settings_hash({"region": "EUR", "decay": 6}, app_settings=settings)

    assert h1 == h2
    assert h1 != h3


def test_simulation_cache_ast_equivalent_requests_avoid_api_call(tmp_path: Path):
    """Test Case 1: 2 requests with AST-equivalent expressions.
    Request 2 is served from cache without triggering an API call.
    """
    api_post_count = 0
    api_get_count = 0

    def mock_handler(request: httpx.Request) -> httpx.Response:
        nonlocal api_post_count, api_get_count
        if request.method == "POST" and request.url.path.endswith("/simulations"):
            api_post_count += 1
            return httpx.Response(201, json={"id": "sim-cache-100"})
        if request.method == "GET" and "/simulations/sim-cache-100" in request.url.path:
            api_get_count += 1
            return httpx.Response(
                200,
                json={
                    "id": "sim-cache-100",
                    "status": "COMPLETE",
                    "alpha": "alpha-cached-1",
                },
            )
        if request.method == "GET" and request.url.path.endswith("/users/self/alphas"):
            api_get_count += 1
            return httpx.Response(
                200,
                json=[
                    {
                        "id": "alpha-cached-1",
                        "is": {"sharpe": 2.15, "fitness": 1.4, "turnover": 0.25},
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
        emergency_stop_path=tmp_path / "stop",
        pause_path=tmp_path / "pause",
        artifact_root=tmp_path / "artifacts",
    )
    adapter = BrainDirectApiAdapter(settings, http_client=client)

    # Request 1: First simulation call (cache miss)
    req1 = SimulationRequest(
        operation_key="op-req-1",
        candidate_id="cand-req-1",
        expression="rank( close )",
        settings={"region": "USA", "universe": "TOP3000"},
    )
    res1 = adapter.simulate(req1)

    assert res1.status == ExternalOperationStatus.SUCCEEDED
    assert res1.metrics["sharpe"] == 2.15
    assert api_post_count == 1
    assert api_get_count >= 1

    # Request 2: AST-equivalent expression with whitespace differences (cache hit)
    req2 = SimulationRequest(
        operation_key="op-req-2",
        candidate_id="cand-req-2",
        expression="rank(close)",
        settings={"region": "USA", "universe": "TOP3000"},
    )
    res2 = adapter.simulate(req2)

    assert res2.status == ExternalOperationStatus.SUCCEEDED
    assert res2.metrics["sharpe"] == 2.15
    assert res2.operation_key == "op-req-2"
    assert res2.candidate_id == "cand-req-2"
    assert any("cache://ast_fingerprint/" in r for r in res2.evidence_refs)

    # Key Assertion: NO additional API POST or GET calls were made for Request 2!
    assert api_post_count == 1
    assert api_get_count == 2


def test_polling_simulation_pending_running_completed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """Test Case 2: Polling simulation transitions correctly from PENDING -> RUNNING -> COMPLETED."""
    poll_stage = 0
    sleep_intervals: list[float] = []

    def mock_sleep(seconds: float) -> None:
        sleep_intervals.append(seconds)

    monkeypatch.setattr(time, "sleep", mock_sleep)

    def mock_handler(request: httpx.Request) -> httpx.Response:
        nonlocal poll_stage
        if request.method == "POST" and request.url.path.endswith("/simulations"):
            return httpx.Response(201, json={"id": "sim-polling-seq"})

        if (
            request.method == "GET"
            and "/simulations/sim-polling-seq" in request.url.path
        ):
            poll_stage += 1
            if poll_stage == 1:
                return httpx.Response(200, json={"status": "PENDING"})
            elif poll_stage == 2:
                return httpx.Response(200, json={"status": "RUNNING"})
            else:
                return httpx.Response(
                    200,
                    json={
                        "id": "sim-polling-seq",
                        "status": "COMPLETED",
                        "alpha": "alpha-seq-1",
                    },
                )

        if request.method == "GET" and request.url.path.endswith("/users/self/alphas"):
            return httpx.Response(
                200,
                json=[{"id": "alpha-seq-1", "is": {"sharpe": 1.95, "fitness": 1.3}}],
            )

        return httpx.Response(404)

    client = httpx.Client(transport=httpx.MockTransport(mock_handler))
    settings = Settings(
        wqb_adapter_mode="direct_api",
        wqb_browser_automation_enabled=True,
        wqb_cookie_string=SecretStr("token=test"),
        wqb_simulation_poll_interval_seconds=1.0,
        wqb_simulation_poll_timeout_seconds=30.0,
        emergency_stop_path=tmp_path / "stop",
        pause_path=tmp_path / "pause",
        artifact_root=tmp_path / "artifacts",
    )
    adapter = BrainDirectApiAdapter(settings, http_client=client)

    req = SimulationRequest(
        operation_key="op-seq-1",
        candidate_id="cand-seq-1",
        expression="ts_rank(close, 5)",
        settings={"region": "USA", "universe": "TOP3000"},
    )
    result = adapter.simulate(req)

    assert result.status == ExternalOperationStatus.SUCCEEDED
    assert result.metrics["sharpe"] == 1.95
    assert poll_stage == 3
    # Exponential backoff sleeps: interval starts at 1.0, backoff factor 1.5
    # 1st sleep (after PENDING): 1.0s, interval becomes 1.5s
    # 2nd sleep (after RUNNING): 1.5s, interval becomes 2.25s
    assert sleep_intervals == [1.0, 1.5]


def test_quotaguard_deducted_only_for_actual_simulations(tmp_path: Path):
    """Test Case 3: QuotaGuard quota is deducted only for actual API simulations, not for cached requests."""
    engine = create_runtime_engine(
        Settings(
            database_url=f"sqlite:///{tmp_path}/quota_test.db",
            emergency_stop_path=tmp_path / "stop",
        )
    )
    initialize_database(engine)
    quota_guard = QuotaGuard(engine)

    api_post_count = 0

    def mock_handler(request: httpx.Request) -> httpx.Response:
        nonlocal api_post_count
        if request.method == "POST" and request.url.path.endswith("/simulations"):
            api_post_count += 1
            return httpx.Response(201, json={"id": f"sim-q-{api_post_count}"})
        if request.method == "GET" and "/simulations/sim-q-" in request.url.path:
            sim_id = request.url.path.split("/")[-1]
            return httpx.Response(
                200,
                json={"id": sim_id, "status": "COMPLETE", "alpha": f"alpha-{sim_id}"},
            )
        if request.method == "GET" and request.url.path.endswith("/users/self/alphas"):
            return httpx.Response(
                200,
                json=[
                    {"id": "alpha-sim-q-1", "is": {"sharpe": 1.6}},
                    {"id": "alpha-sim-q-2", "is": {"sharpe": 2.0}},
                ],
            )
        return httpx.Response(404)

    client = httpx.Client(transport=httpx.MockTransport(mock_handler))
    settings = Settings(
        wqb_adapter_mode="direct_api",
        wqb_browser_automation_enabled=True,
        wqb_cookie_string=SecretStr("token=test"),
        wqb_daily_simulation_limit=10,
        wqb_simulation_poll_interval_seconds=0.01,
        emergency_stop_path=tmp_path / "stop",
        pause_path=tmp_path / "pause",
        artifact_root=tmp_path / "artifacts",
    )
    adapter = BrainDirectApiAdapter(
        settings, quota_guard=quota_guard, http_client=client
    )

    # Initial used quota
    assert quota_guard.simulations_used_today("simulation") == 0

    # 1st request: AST expression ts_rank(open, 10) -> API call -> Quota = 1
    res1 = adapter.simulate(
        SimulationRequest(
            operation_key="op-q1",
            candidate_id="cand-q1",
            expression="ts_rank(open, 10)",
            settings={"region": "USA", "universe": "TOP3000"},
        )
    )
    assert res1.status == ExternalOperationStatus.SUCCEEDED
    assert quota_guard.simulations_used_today("simulation") == 1
    assert api_post_count == 1

    # 2nd request: AST equivalent ts_rank( open, 10.0 ) -> CACHE HIT -> Quota stays 1
    res2 = adapter.simulate(
        SimulationRequest(
            operation_key="op-q2",
            candidate_id="cand-q2",
            expression="ts_rank( open, 10.0 )",
            settings={"region": "USA", "universe": "TOP3000"},
        )
    )
    assert res2.status == ExternalOperationStatus.SUCCEEDED
    assert quota_guard.simulations_used_today("simulation") == 1  # Quota unchanged!
    assert api_post_count == 1  # API call count unchanged!

    # 3rd request: Different AST expression ts_rank(close, 5) -> API call -> Quota = 2
    res3 = adapter.simulate(
        SimulationRequest(
            operation_key="op-q3",
            candidate_id="cand-q3",
            expression="ts_rank(close, 5)",
            settings={"region": "USA", "universe": "TOP3000"},
        )
    )
    assert res3.status == ExternalOperationStatus.SUCCEEDED
    assert quota_guard.simulations_used_today("simulation") == 2  # Quota incremented
    assert api_post_count == 2


def test_simulation_cache_expiration(tmp_path: Path):
    """Test that cache entries older than max_age_days are not returned."""
    cache = SimulationCache()
    now = datetime.now(timezone.utc)
    old_time = now - timedelta(days=31)

    fp = compute_ast_fingerprint("rank(volume)")
    set_hash = compute_settings_hash({})

    mock_res = SimulationResult(
        operation_key="op-old",
        candidate_id="cand-old",
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.REAL,
        external_id="sim-old",
        alpha_id="alpha-old",
        expression="rank(volume)",
        metrics={"sharpe": 1.5},
        observed_at=old_time,
    )
    cache.put(fp, set_hash, mock_res)

    # Query with max_age_days=30 -> returns None (expired)
    res = cache.get(fp, set_hash, max_age_days=30.0, now=now)
    assert res is None


def test_browser_agent_cache_integration(tmp_path: Path):
    """Test that BrowserAgent exposes simulation_cache and uses AST cache via adapter."""

    def mock_handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST" and request.url.path.endswith("/simulations"):
            return httpx.Response(201, json={"id": "sim-ba-1"})
        if request.method == "GET" and "/simulations/sim-ba-1" in request.url.path:
            return httpx.Response(
                200,
                json={"id": "sim-ba-1", "status": "COMPLETE", "alpha": "alpha-ba-1"},
            )
        if request.method == "GET" and request.url.path.endswith("/users/self/alphas"):
            return httpx.Response(
                200, json=[{"id": "alpha-ba-1", "is": {"sharpe": 2.0}}]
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

    assert agent.simulation_cache is not None

    req1 = SimulationRequest(
        operation_key="op-ba-1",
        candidate_id="cand-ba-1",
        expression="rank(returns)",
        settings={"region": "USA"},
    )
    res1 = agent.simulate(req1)
    assert res1.status == ExternalOperationStatus.SUCCEEDED

    # 2nd request through BrowserAgent with AST equivalent
    req2 = SimulationRequest(
        operation_key="op-ba-2",
        candidate_id="cand-ba-2",
        expression="rank( returns )",
        settings={"region": "USA"},
    )
    res2 = agent.simulate(req2)
    assert res2.status == ExternalOperationStatus.SUCCEEDED
    assert res2.candidate_id == "cand-ba-2"
    assert any("cache://ast_fingerprint/" in ref for ref in res2.evidence_refs)


def test_simulate_batch_spawns_subspan_for_cache_hits(tmp_path):
    """Verify simulate_batch creates a wq.simulate subspan for cache-hit candidates."""

    def mock_handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST" and "/simulations" in str(request.url):
            return httpx.Response(
                201,
                headers={
                    "Location": "https://api.worldquantbrain.com/simulations/sim-cache-trace-1"
                },
            )
        if request.method == "GET" and "/simulations/sim-cache-trace-1" in str(
            request.url
        ):
            return httpx.Response(
                200,
                json={"status": "COMPLETE", "alpha": "alpha-cache-trace-1"},
            )
        if request.method == "GET" and "/alphas/alpha-cache-trace-1" in str(
            request.url
        ):
            return httpx.Response(
                200,
                json={
                    "id": "alpha-cache-trace-1",
                    "is": {"sharpe": 1.6, "fitness": 1.2, "turnover": 0.05},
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

    req1 = SimulationRequest(
        operation_key="op-trace-1",
        candidate_id="cand-trace-1",
        expression="rank(close)",
        settings={"region": "USA"},
    )
    # First simulation populates the cache
    adapter.simulate(req1)

    # Now simulate_batch with req2 having identical AST
    req2 = SimulationRequest(
        operation_key="op-trace-2",
        candidate_id="cand-trace-2",
        expression="rank( close )",
        settings={"region": "USA"},
    )

    with patch.object(LangfuseTracer, "trace_span") as mock_trace_span:
        results = adapter.simulate_batch([req2])
        assert len(results) == 1
        assert results[0].candidate_id == "cand-trace-2"
        assert any(
            "cache://ast_fingerprint/" in ref for ref in results[0].evidence_refs
        )

        # Check that a wq.simulate span was created for the cache-hit candidate
        cache_spans = [
            call
            for call in mock_trace_span.call_args_list
            if call.kwargs.get("name") == "wq.simulate"
            and call.kwargs.get("metadata", {}).get("candidate_id") == "cand-trace-2"
        ]
        assert len(cache_spans) == 1
        assert cache_spans[0].kwargs.get("metadata", {}).get("cached") is True
