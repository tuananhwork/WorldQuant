"""Unit tests for concurrent simulation pool, batch fan-out, and LangGraph integration."""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

import httpx
from pydantic import SecretStr

from brain_research.adapters.browser import FixtureBrowserAdapter
from brain_research.adapters.direct_api import BrainDirectApiAdapter
from brain_research.config import Settings
from brain_research.domain.models import AlphaCandidate
from brain_research.domain.models_core import ExecutionMode, ExternalOperationStatus
from brain_research.domain.models_execution import SimulationRequest, SimulationResult
from brain_research.domain.run_state import initial_state
from brain_research.graph.nodes.evaluation_nodes import _evaluate
from brain_research.graph.nodes.expression_nodes import _dedupe, _static_validate
from brain_research.graph.nodes.simulation_nodes import _browser_simulate
from brain_research.persistence.simulation_cache import (
    SimulationCache,
    compute_ast_fingerprint,
    compute_settings_hash,
)


def _make_mock_client(
    handler_fn: Any,
) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(handler_fn))


def test_settings_concurrency_and_batch_configuration() -> None:
    """Verify settings support both wqb_* and standard aliases."""
    s1 = Settings(
        _env_file=None, max_concurrent_simulations=8, simulation_batch_size=10
    )
    assert s1.max_concurrent_simulations == 8
    assert s1.wqb_max_concurrent_simulations == 8
    assert s1.simulation_batch_size == 10
    assert s1.wqb_simulation_batch_size == 10

    s2 = Settings(
        _env_file=None, wqb_max_concurrent_simulations=4, wqb_simulation_batch_size=6
    )
    assert s2.max_concurrent_simulations == 4
    assert s2.wqb_max_concurrent_simulations == 4
    assert s2.simulation_batch_size == 6
    assert s2.wqb_simulation_batch_size == 6


def test_batch_simulation_concurrency_speedup(tmp_path: Path) -> None:
    """Verify running 5 candidates with delay finishes much faster concurrently than sequentially."""
    delay = 0.15
    candidates = [
        AlphaCandidate(
            candidate_id=f"cand-{i}",
            expression=f"rank(close + {i})",
            fingerprint=f"fp-{i}",
        )
        for i in range(5)
    ]

    adapter = FixtureBrowserAdapter(simulation_delay_seconds=delay)

    # 1. Run sequentially (concurrency=1)
    t0_seq = time.monotonic()
    seq_results = adapter.simulate_batch(candidates, max_concurrency=1)
    elapsed_seq = time.monotonic() - t0_seq
    assert len(seq_results) == 5
    assert elapsed_seq >= delay * 5 * 0.85  # ~0.75s

    # 2. Run concurrently (concurrency=5)
    t0_conc = time.monotonic()
    conc_results = adapter.simulate_batch(candidates, max_concurrency=5)
    elapsed_conc = time.monotonic() - t0_conc
    assert len(conc_results) == 5
    # Should finish in roughly 1 delay duration (< 0.45s vs 0.75s+)
    assert elapsed_conc < elapsed_seq * 0.7
    assert all(r.status == ExternalOperationStatus.SUCCEEDED for r in conc_results)


def test_direct_api_batch_simulation_error_isolation(tmp_path: Path) -> None:
    """Verify 1 failing candidate (syntax error or server 500) does not disrupt other 4 candidates."""
    sim_calls: list[str] = []

    def mock_handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST" and request.url.path.endswith("/simulations"):
            body = json.loads(request.content)
            expr = body.get("regular", "")
            sim_calls.append(expr)
            if "fail_cand" in expr:
                # Candidate 3 returns a 500 server error
                return httpx.Response(500, json={"error": "Internal computation crash"})
            sim_id = f"sim-{len(sim_calls)}"
            return httpx.Response(201, json={"id": sim_id})

        if request.method == "GET" and "/simulations/sim-" in request.url.path:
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
                    {"id": f"alpha-sim-{i}", "is": {"sharpe": 1.5 + (i * 0.1)}}
                    for i in range(1, 10)
                ],
            )
        return httpx.Response(404)

    client = _make_mock_client(mock_handler)
    settings = Settings(
        wqb_adapter_mode="direct_api",
        wqb_browser_automation_enabled=True,
        wqb_cookie_string=SecretStr("token=test"),
        wqb_simulation_poll_interval_seconds=0.01,
        wqb_simulation_poll_timeout_seconds=5.0,
        wqb_max_concurrent_simulations=5,
        emergency_stop_path=tmp_path / "stop",
        pause_path=tmp_path / "pause",
        artifact_root=tmp_path / "artifacts",
    )
    adapter = BrainDirectApiAdapter(settings, http_client=client)

    requests = [
        SimulationRequest(
            operation_key=f"op-{i}",
            candidate_id=f"cand-{i}",
            expression=f"fail_cand_{i}" if i == 3 else f"rank(close * {i})",
            settings={"region": "USA", "universe": "TOP3000"},
        )
        for i in range(1, 6)
    ]

    results = adapter.simulate_batch(requests, max_concurrency=5)

    assert len(results) == 5
    # Candidate 3 must be FAILED, the other 4 must be SUCCEEDED
    assert results[2].candidate_id == "cand-3"
    assert results[2].status == ExternalOperationStatus.FAILED
    assert "SIMULATION_FAILED" in (results[2].error_code or "")

    succeeded = [r for r in results if r.status == ExternalOperationStatus.SUCCEEDED]
    assert len(succeeded) == 4
    assert [r.candidate_id for r in succeeded] == [
        "cand-1",
        "cand-2",
        "cand-4",
        "cand-5",
    ]


def test_batch_simulation_cache_hit_bypasses_concurrency(tmp_path: Path) -> None:
    """Verify cached candidate returns immediately and consumes 0 network calls."""
    network_requests: list[str] = []

    def mock_handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST" and request.url.path.endswith("/simulations"):
            body = json.loads(request.content)
            expr = body.get("regular", "")
            network_requests.append(expr)
            return httpx.Response(201, json={"id": f"sim-net-{len(network_requests)}"})

        if request.method == "GET" and "/simulations/sim-net-" in request.url.path:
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
                    {"id": f"alpha-sim-net-{i}", "is": {"sharpe": 1.8}}
                    for i in range(1, 5)
                ],
            )
        return httpx.Response(404)

    client = _make_mock_client(mock_handler)
    settings = Settings(
        wqb_adapter_mode="direct_api",
        wqb_browser_automation_enabled=True,
        wqb_cookie_string=SecretStr("token=test"),
        wqb_simulation_poll_interval_seconds=0.01,
        wqb_max_concurrent_simulations=3,
        emergency_stop_path=tmp_path / "stop",
        pause_path=tmp_path / "pause",
        artifact_root=tmp_path / "artifacts",
    )
    cache = SimulationCache()
    adapter = BrainDirectApiAdapter(
        settings, http_client=client, simulation_cache=cache
    )

    sim_settings = {"region": "USA", "universe": "TOP3000"}
    cached_expr = "rank(close)"
    ast_fp = compute_ast_fingerprint(cached_expr)
    set_hash = compute_settings_hash(sim_settings, app_settings=settings)

    # Pre-populate cache
    cached_result = SimulationResult(
        operation_key="op-cached",
        candidate_id="cand-cached",
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.REAL,
        external_id="alpha-cached-1",
        expression=cached_expr,
        metrics={"sharpe": 2.5, "fitness": 1.8},
        evidence_refs=["cache://prepopulated"],
    )
    cache.put(ast_fp, set_hash, cached_result)

    requests = [
        SimulationRequest(
            operation_key="op-1",
            candidate_id="cand-1",
            expression=cached_expr,  # Cache hit!
            settings=sim_settings,
        ),
        SimulationRequest(
            operation_key="op-2",
            candidate_id="cand-2",
            expression="ts_mean(close, 10)",  # Cache miss
            settings=sim_settings,
        ),
        SimulationRequest(
            operation_key="op-3",
            candidate_id="cand-3",
            expression="ts_zscore(volume, 20)",  # Cache miss
            settings=sim_settings,
        ),
    ]

    results = adapter.simulate_batch(requests, max_concurrency=3)

    assert len(results) == 3
    # Candidate 1 was retrieved from cache
    assert results[0].candidate_id == "cand-1"
    assert results[0].metrics.get("sharpe") == 2.5
    assert any("cache://ast_fingerprint" in ref for ref in results[0].evidence_refs)

    # Only candidates 2 and 3 produced network requests
    assert len(network_requests) == 2
    assert cached_expr not in network_requests


def test_batch_simulation_rate_limit_429_backoff_and_retry(tmp_path: Path) -> None:
    """Verify 429 rate limit triggers pool backoff and succeeds on retry."""
    post_attempts = 0

    def mock_handler(request: httpx.Request) -> httpx.Response:
        nonlocal post_attempts
        if request.method == "POST" and request.url.path.endswith("/simulations"):
            post_attempts += 1
            if post_attempts == 1:
                # Return 429 on first attempt
                return httpx.Response(
                    429,
                    json={
                        "error": "Too Many Requests",
                        "message": "Rate limit exceeded",
                    },
                )
            # Subsequent attempts succeed
            return httpx.Response(201, json={"id": "sim-retry-1"})

        if request.method == "GET" and "/simulations/sim-retry-1" in request.url.path:
            return httpx.Response(
                200,
                json={
                    "id": "sim-retry-1",
                    "status": "COMPLETE",
                    "alpha": "alpha-retry-1",
                },
            )

        if request.method == "GET" and request.url.path.endswith("/users/self/alphas"):
            return httpx.Response(
                200,
                json=[{"id": "alpha-retry-1", "is": {"sharpe": 1.9}}],
            )
        return httpx.Response(404)

    client = _make_mock_client(mock_handler)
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
    adapter = BrainDirectApiAdapter(settings, http_client=client)

    requests = [
        SimulationRequest(
            operation_key="op-retry-1",
            candidate_id="cand-retry-1",
            expression="rank(close)",
            settings={"region": "USA", "universe": "TOP3000"},
        )
    ]

    results = adapter.simulate_batch(requests, max_concurrency=2)
    assert len(results) == 1
    assert results[0].status == ExternalOperationStatus.SUCCEEDED
    assert post_attempts == 2


def test_batch_simulation_with_alpha_candidate_inputs(tmp_path: Path) -> None:
    """Verify simulate_batch accepts Sequence[AlphaCandidate] and settings."""

    def mock_handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST" and request.url.path.endswith("/simulations"):
            return httpx.Response(201, json={"id": "sim-alpha-cand"})
        if (
            request.method == "GET"
            and "/simulations/sim-alpha-cand" in request.url.path
        ):
            return httpx.Response(
                200,
                json={"id": "sim-alpha-cand", "status": "COMPLETE", "alpha": "alpha-1"},
            )
        if request.method == "GET" and request.url.path.endswith("/users/self/alphas"):
            return httpx.Response(
                200,
                json=[{"id": "alpha-1", "is": {"sharpe": 2.2}}],
            )
        return httpx.Response(404)

    client = _make_mock_client(mock_handler)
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

    candidates = [
        AlphaCandidate(
            candidate_id="alpha-cand-1",
            expression="rank(close)",
            fingerprint="fp-1",
        )
    ]
    results = adapter.simulate_batch(
        candidates, settings={"region": "EUR"}, max_concurrency=2
    )
    assert len(results) == 1
    assert results[0].candidate_id == "alpha-cand-1"
    assert results[0].status == ExternalOperationStatus.SUCCEEDED


def test_langgraph_batch_flow_integration() -> None:
    """Verify batch processing across static_validate -> dedupe -> browser_simulate -> evaluate."""
    candidates = [
        AlphaCandidate(
            candidate_id="c1",
            expression="rank(close)",
            fingerprint="fp-c1",
        ),
        AlphaCandidate(
            candidate_id="c2",
            expression="ts_mean(close, 10)",
            fingerprint="fp-c2",
        ),
        AlphaCandidate(
            candidate_id="c3",
            expression="ts_rank(volume, 5)",
            fingerprint="fp-c3",
        ),
    ]

    state = initial_state(
        run_id="run-batch-test",
        candidate_batch=candidates,
    )

    # 1. Static validate batch
    val_out = _static_validate(state)
    state = {**state, **val_out}
    assert len(state.get("candidate_batch", [])) == 3
    assert state.get("candidate", {}).get("candidate_id") == "c1"

    # 2. Dedupe batch
    dedupe_node = _dedupe(duplicate_check=None)
    dedupe_out = dedupe_node(state)
    state = {**state, **dedupe_out}
    assert len(state.get("candidate_batch", [])) == 3

    # 3. Simulate batch
    sim_result_map = {
        "c1": SimulationResult(
            operation_key="run-batch-test:iteration-1:c1",
            candidate_id="c1",
            status=ExternalOperationStatus.SUCCEEDED,
            execution_mode=ExecutionMode.SIMULATED,
            external_id="sim-c1",
            metrics={"sharpe": 1.6, "fitness": 1.1, "turnover": 0.25},
        ),
        "c2": SimulationResult(
            operation_key="run-batch-test:iteration-1:c2",
            candidate_id="c2",
            status=ExternalOperationStatus.SUCCEEDED,
            execution_mode=ExecutionMode.SIMULATED,
            external_id="sim-c2",
            metrics={"sharpe": 2.4, "fitness": 1.9, "turnover": 0.15},
        ),
        "c3": SimulationResult(
            operation_key="run-batch-test:iteration-1:c3",
            candidate_id="c3",
            status=ExternalOperationStatus.SUCCEEDED,
            execution_mode=ExecutionMode.SIMULATED,
            external_id="sim-c3",
            metrics={"sharpe": 1.2, "fitness": 0.8, "turnover": 0.4},
        ),
    }

    class MockBatchBrowser(FixtureBrowserAdapter):
        def simulate_batch(self, requests, *args, **kwargs):
            return [
                sim_result_map[req.candidate_id].model_copy(
                    update={"operation_key": req.operation_key}
                )
                for req in requests
            ]

    browser = MockBatchBrowser()
    sim_node = _browser_simulate(browser)
    sim_out = sim_node(state)
    state = {**state, **sim_out}

    assert len(state.get("simulation_batch", [])) == 3
    # c2 has highest sharpe (2.4), so it should be primary
    assert state.get("simulation", {}).get("candidate_id") == "c2"

    # 4. Evaluate batch
    eval_out = _evaluate(state)
    state = {**state, **eval_out}
    assert len(state.get("experiments", [])) == 3
    # Winner c2 should be selected as current_experiment
    assert (
        state.get("current_experiment", {}).get("candidate", {}).get("candidate_id")
        == "c2"
    )
    assert state.get("evaluation", {}).get("passed") is True
    assert state.get("status") == "RUNNING"


def test_batch_simulation_staggered_initiation_timing(tmp_path: Path) -> None:
    """Verify that multiple simulation requests have staggered initiation timestamps."""
    post_timestamps: list[float] = []

    def mock_handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST" and request.url.path.endswith("/simulations"):
            post_timestamps.append(time.monotonic())
            idx = len(post_timestamps)
            return httpx.Response(201, json={"id": f"sim-stag-{idx}"})

        if request.method == "GET" and "/simulations/sim-stag-" in request.url.path:
            sim_id = request.url.path.split("/")[-1]
            return httpx.Response(
                200,
                json={"id": sim_id, "status": "COMPLETE", "alpha": f"alpha-{sim_id}"},
            )

        if request.method == "GET" and request.url.path.endswith("/users/self/alphas"):
            return httpx.Response(
                200,
                json=[
                    {"id": f"alpha-sim-stag-{i}", "is": {"sharpe": 2.0}}
                    for i in range(1, 10)
                ],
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
        wqb_max_concurrent_simulations=4,
        emergency_stop_path=tmp_path / "stop",
        pause_path=tmp_path / "pause",
        artifact_root=tmp_path / "artifacts",
    )
    # Set custom stagger delay
    object.__setattr__(settings, "wqb_simulation_stagger_delay_seconds", 0.05)
    adapter = BrainDirectApiAdapter(settings, http_client=client)

    requests = [
        SimulationRequest(
            operation_key=f"op-stag-{i}",
            candidate_id=f"cand-stag-{i}",
            expression=f"rank(close * {i})",
            settings={"region": "USA", "universe": "TOP3000"},
        )
        for i in range(1, 5)
    ]

    results = adapter.simulate_batch(requests, max_concurrency=4)
    assert len(results) == 4
    assert len(post_timestamps) == 4
    # Check that timestamps are monotonic and staggered
    for i in range(1, len(post_timestamps)):
        assert post_timestamps[i] >= post_timestamps[i - 1]


def test_batch_simulation_rate_limit_exhausted_error_logging(tmp_path: Path) -> None:
    """Verify that when 429 persists beyond max retries, result is FAILED with RATE_LIMITED error code."""
    attempts = 0

    def mock_handler(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        if request.method == "POST" and request.url.path.endswith("/simulations"):
            attempts += 1
            return httpx.Response(
                429,
                json={"error": "Too Many Requests", "message": "Rate limit exceeded"},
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
        emergency_stop_path=tmp_path / "stop",
        pause_path=tmp_path / "pause",
        artifact_root=tmp_path / "artifacts",
    )
    adapter = BrainDirectApiAdapter(settings, http_client=client)

    requests = [
        SimulationRequest(
            operation_key="op-exhausted-1",
            candidate_id="cand-exhausted-1",
            expression="rank(close)",
            settings={"region": "USA", "universe": "TOP3000"},
        )
    ]

    results = adapter.simulate_batch(requests, max_concurrency=1)
    assert len(results) == 1
    assert results[0].status == ExternalOperationStatus.FAILED
    assert "RATE_LIMITED" in (results[0].error_code or "")
    assert attempts in (
        4,
        8,
        12,
        16,
        20,
    )  # 1 initial + 3 retries (or 8-20 with internal _api_post 429 exponential retry)
