"""Unit tests for simulation error classification, candidate id collision resilience,
and failed simulation store lookup behavior.
"""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import httpx
from pydantic import SecretStr

from brain_research.adapters.auth import BrainAuthSession
from brain_research.adapters.direct_api import BrainDirectApiAdapter
from brain_research.application.generation import AlphaGenerator, GeneratedAlphaBatch
from brain_research.application.llm import OpenAICompatibleClient
from brain_research.config import Settings
from brain_research.domain.alpha import default_catalog
from brain_research.domain.models import (
    AlphaCandidate,
    CandidateStatus,
    ExecutionMode,
    ExternalOperationStatus,
    ResearchClaim,
    ResearchPacket,
    RunStatus,
    SimulationRequest,
    SimulationResult,
)
from brain_research.graph.autonomous import _browser_simulate, _route_after_simulation
from brain_research.graph.state import GraphStateModel
from brain_research.persistence.runtime import (
    DomainStateRepository,
    create_runtime_engine,
    initialize_database,
)


def _make_mock_client(expressions: list[str]) -> OpenAICompatibleClient:
    mock_client = MagicMock(spec=OpenAICompatibleClient)
    mock_client.complete_json.return_value = GeneratedAlphaBatch(
        hypothesis="Testing hypothesis for alpha expressions",
        expressions=expressions,
        rationale=["Testing rationale"],
    )
    mock_client.current_model_name = "test-model"
    mock_client.last_usage = {
        "prompt_tokens": 100,
        "completion_tokens": 50,
        "total_tokens": 150,
    }
    return mock_client


def _make_packet(packet_id: str = "pkt-test-01") -> ResearchPacket:
    return ResearchPacket(
        packet_id=packet_id,
        created_at=datetime.now(timezone.utc),
        source_manifest=["src-1"],
        hypothesis="Momentum and volume interaction produces robust alpha",
        formula_patterns=["ts_decay_linear(rank(close), 10)"],
        claims=[
            ResearchClaim(
                claim_id="c1",
                text="High momentum stocks outperform",
                source_ids=["src-1"],
                as_of=datetime.now(timezone.utc),
                leakage_checked=True,
            )
        ],
    )


# ---------------------------------------------------------------------------
# Task 1 Tests: Candidate ID Uniqueness & Length Bounds
# ---------------------------------------------------------------------------


def test_distinct_candidate_ids_across_multiple_batches_for_same_packet():
    """AlphaGenerator must produce distinct candidate_ids across multiple batches for the same packet."""
    client = _make_mock_client(
        ["ts_decay_linear(rank(close), 10)", "ts_decay_linear(rank(volume), 10)"]
    )
    catalog = default_catalog()
    generator = AlphaGenerator(client=client, catalog=catalog, max_candidates=2)
    packet = _make_packet("pkt-same-packet-id")

    batch_1 = generator.generate(packet)
    batch_2 = generator.generate(packet)

    ids_1 = [c.candidate_id for c in batch_1.candidates]
    ids_2 = [c.candidate_id for c in batch_2.candidates]

    assert len(ids_1) == 2
    assert len(ids_2) == 2

    # Verify all candidate IDs across both batches are unique
    all_ids = ids_1 + ids_2
    assert len(set(all_ids)) == len(all_ids), (
        f"Duplicate candidate IDs found: {all_ids}"
    )

    # Verify ID length safety (bounded to <= 48 chars)
    for cid in all_ids:
        assert len(cid) <= 48, f"Candidate ID exceeded 48 chars: {cid} (len={len(cid)})"
        assert cid.startswith("candidate-pkt-same-packet-id") or cid.startswith(
            "candidate-"
        )


def test_fallback_candidate_ids_unique_across_generations():
    """Fallback candidates must also generate distinct candidate IDs across invocations."""
    client = _make_mock_client(["invalid_expression_syntax_xxx()"])
    catalog = default_catalog()
    generator = AlphaGenerator(client=client, catalog=catalog, max_candidates=3)
    packet = _make_packet("pkt-fallback-test")

    batch_1 = generator.generate(packet)
    batch_2 = generator.generate(packet)

    ids_1 = [c.candidate_id for c in batch_1.candidates]
    ids_2 = [c.candidate_id for c in batch_2.candidates]

    assert len(ids_1) > 0
    assert len(ids_2) > 0

    all_ids = ids_1 + ids_2
    assert len(set(all_ids)) == len(all_ids), (
        f"Duplicate fallback candidate IDs found: {all_ids}"
    )
    for cid in all_ids:
        assert len(cid) <= 48


# ---------------------------------------------------------------------------
# Task 2 Tests: Simulation Error Handling & Classification in direct_api.py
# ---------------------------------------------------------------------------


def test_server_error_simulation_returns_failed_status_not_unknown(tmp_path: Path):
    """When WorldQuant BRAIN API returns status='ERROR' (e.g. incompatible unit or compile error),

    SimulationResult must have status=FAILED, execution_mode=REAL, and not UNKNOWN_EXTERNAL_RESULT.
    """

    def mock_handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST" and request.url.path.endswith("/simulations"):
            return httpx.Response(
                201,
                headers={"Location": "/simulations/sim-err-123"},
                json={"id": "sim-err-123"},
            )
        if request.method == "GET" and request.url.path.endswith(
            "/simulations/sim-err-123"
        ):
            return httpx.Response(
                200,
                json={
                    "id": "sim-err-123",
                    "status": "ERROR",
                    "message": "Incompatible unit for operator 'densify': expected Unit[Group:1], got continuous matrix",
                },
            )
        return httpx.Response(404)

    settings = Settings(
        wqb_api_base_url="https://api.worldquantbrain.com",
        wqb_cookie_string=SecretStr("mock_cookie=1"),
        emergency_stop_path=tmp_path / "stop",
        wqb_simulation_poll_interval_seconds=0.01,
        wqb_simulation_poll_timeout_seconds=5.0,
    )
    auth = BrainAuthSession(settings)
    adapter = BrainDirectApiAdapter(
        settings=settings,
        auth_session=auth,
        http_client=httpx.Client(transport=httpx.MockTransport(mock_handler)),
    )

    req = SimulationRequest(
        operation_key="run-1:iter-1:cand-err-1",
        candidate_id="cand-err-1",
        expression="densify(pe)",
        settings={"universe": "TOP3000"},
    )
    res = adapter.simulate(req)

    assert res.status == ExternalOperationStatus.FAILED
    assert res.execution_mode == ExecutionMode.REAL
    assert "Incompatible unit" in (res.error_code or "")
    assert res.status != ExternalOperationStatus.UNKNOWN_EXTERNAL_RESULT


def test_simulation_store_lookup_failed_simulation_returns_failed(tmp_path: Path):
    """When a simulation has previously FAILED in simulation_store,

    subsequent simulate() calls must return the FAILED result rather than UNKNOWN_EXTERNAL_RESULT.
    """
    db_path = tmp_path / "runtime.sqlite"
    settings = Settings(
        database_url=f"sqlite:///{db_path}",
        wqb_api_base_url="https://api.worldquantbrain.com",
        wqb_cookie_string=SecretStr("mock_cookie=1"),
        emergency_stop_path=tmp_path / "stop",
        wqb_simulation_poll_interval_seconds=0.01,
        wqb_simulation_poll_timeout_seconds=5.0,
    )
    engine = create_runtime_engine(settings)
    initialize_database(engine)
    repo = DomainStateRepository(engine)
    auth = BrainAuthSession(settings)

    call_count = 0

    def mock_handler(request: httpx.Request) -> httpx.Response:
        nonlocal call_count
        call_count += 1
        if request.method == "POST" and request.url.path.endswith("/simulations"):
            return httpx.Response(
                201,
                headers={"Location": "/simulations/sim-fail-456"},
                json={"id": "sim-fail-456"},
            )
        if request.method == "GET" and request.url.path.endswith(
            "/simulations/sim-fail-456"
        ):
            return httpx.Response(
                200,
                json={
                    "id": "sim-fail-456",
                    "status": "FAILED",
                    "error": "Syntax error in expression",
                },
            )
        return httpx.Response(404)

    adapter = BrainDirectApiAdapter(
        settings=settings,
        auth_session=auth,
        http_client=httpx.Client(transport=httpx.MockTransport(mock_handler)),
        simulation_store=repo,
    )

    req = SimulationRequest(
        operation_key="run-1:iter-1:cand-fail-456",
        candidate_id="cand-fail-456",
        expression="invalid_syntax_expression",
        settings={"universe": "TOP3000"},
    )

    # First call runs simulation and saves FAILED result to repo
    res1 = adapter.simulate(req)
    assert res1.status == ExternalOperationStatus.FAILED
    assert res1.execution_mode == ExecutionMode.REAL

    # Second call uses existing simulation from store
    res2 = adapter.simulate(req)
    assert res2.status == ExternalOperationStatus.FAILED
    assert res2.status != ExternalOperationStatus.UNKNOWN_EXTERNAL_RESULT
    assert res2.error_code != "SIMULATION_RESERVATION_REQUIRES_RECONCILIATION"


def test_network_failure_completes_real_simulation_reservation(
    tmp_path: Path, monkeypatch: Any
):
    monkeypatch.setattr("time.sleep", lambda _: None)
    db_path = tmp_path / "runtime-network-failure.sqlite"
    settings = Settings(
        database_url=f"sqlite:///{db_path}",
        wqb_api_base_url="https://api.worldquantbrain.com",
        wqb_cookie_string=SecretStr("mock_cookie=1"),
        wqb_browser_automation_enabled=True,
        emergency_stop_path=tmp_path / "stop",
        wqb_simulation_poll_interval_seconds=0.01,
        wqb_simulation_poll_timeout_seconds=5.0,
    )
    engine = create_runtime_engine(settings)
    initialize_database(engine)
    repo = DomainStateRepository(engine)

    def mock_handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST" and request.url.path.endswith("/simulations"):
            return httpx.Response(
                201,
                headers={"Location": "/simulations/sim-dns-789"},
                json={"id": "sim-dns-789"},
            )
        raise httpx.ConnectError(
            "Temporary failure in name resolution", request=request
        )

    adapter = BrainDirectApiAdapter(
        settings=settings,
        auth_session=BrainAuthSession(settings),
        http_client=httpx.Client(transport=httpx.MockTransport(mock_handler)),
        simulation_store=repo,
    )
    request = SimulationRequest(
        operation_key="run-1:iter-1:cand-dns-789",
        candidate_id="cand-dns-789",
        expression="rank(close)",
        settings={"universe": "TOP3000"},
    )

    result = adapter.simulate(request)
    persisted = repo.get_simulation(request.operation_key)

    assert result.status == ExternalOperationStatus.FAILED
    assert result.external_id == "sim-dns-789"
    assert "name resolution" in (result.error_code or "")
    assert persisted is not None
    assert persisted.status == ExternalOperationStatus.FAILED
    assert persisted.error_code == result.error_code
    assert persisted.evidence_refs


# ---------------------------------------------------------------------------
# Task 2 Tests: Graph Integration in autonomous.py
# ---------------------------------------------------------------------------


def test_browser_simulate_server_error_marks_candidate_rejected_early_and_keeps_running():
    """When candidate simulation fails with status=FAILED,

    _browser_simulate marks candidate as REJECTED_EARLY, keeps run status RUNNING,
    and _route_after_simulation routes to persist_memory.
    """
    mock_browser = MagicMock()

    def _mock_simulate(req: SimulationRequest) -> SimulationResult:
        return SimulationResult(
            operation_key=req.operation_key,
            candidate_id=req.candidate_id,
            status=ExternalOperationStatus.FAILED,
            execution_mode=ExecutionMode.REAL,
            error_code="SIMULATION_ERROR: Incompatible unit for operator densify",
        )

    mock_browser.simulate.side_effect = _mock_simulate
    mock_browser.simulate_batch.side_effect = lambda reqs: [
        _mock_simulate(r) for r in reqs
    ]

    cand = AlphaCandidate(
        candidate_id="cand-err-1",
        expression="ts_decay_linear(rank(close), 10)",
        fingerprint="fp-decay-close",
        status=CandidateStatus.STATIC_VALID,
    )
    initial_state = GraphStateModel(
        run_id="run-test",
        iteration_id="iter-1",
        candidate=cand,
    )
    state_dict = initial_state.to_state()

    node_func = _browser_simulate(mock_browser)
    output_state = node_func(state_dict)

    # Candidate status should be REJECTED_EARLY
    cand_output = output_state["candidate"]
    assert cand_output["status"] == CandidateStatus.REJECTED_EARLY.value

    # Run status must remain RUNNING
    assert output_state["status"] == RunStatus.RUNNING.value

    # Simulation status must be FAILED
    assert output_state["simulation"]["status"] == ExternalOperationStatus.FAILED.value

    # Router should route to persist_memory instead of reconcile
    merged_state = {**state_dict, **output_state}
    route = _route_after_simulation(merged_state)
    assert route == "persist_memory"


def test_browser_simulate_fail_fast_keeps_failed_simulation_details():
    """Fail-fast must not discard the failed external result from graph state."""
    mock_browser = MagicMock()

    def _failed(req: SimulationRequest) -> SimulationResult:
        return SimulationResult(
            operation_key=req.operation_key,
            candidate_id=req.candidate_id,
            status=ExternalOperationStatus.FAILED,
            execution_mode=ExecutionMode.REAL,
            external_id=f"sim-{req.candidate_id}",
            error_code="SIMULATION_ERROR: invalid event input",
        )

    mock_browser.simulate_batch.side_effect = lambda reqs: [
        _failed(req) for req in reqs
    ]
    candidate = AlphaCandidate(
        candidate_id="cand-fail-fast",
        expression="rank(close)",
        fingerprint="fp-fail-fast",
        status=CandidateStatus.STATIC_VALID,
    )
    state = GraphStateModel(
        run_id="run-fail-fast",
        iteration_id="iter-1",
        candidate=candidate,
    ).to_state()
    node = _browser_simulate(mock_browser)

    node(state)
    node(state)
    output = node(state)

    assert output["status"] == RunStatus.BLOCKED.value
    assert output["simulation_status"] == ExternalOperationStatus.FAILED.value
    assert output["simulation"]["external_id"] == "sim-cand-fail-fast"
    assert output["simulation"]["error_code"] == "SIMULATION_ERROR: invalid event input"
    assert output["extraction_status"] == "FAILED"
