"""Unit and integration tests for the UI Dashboard API & SSE Stream."""

from __future__ import annotations

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from brain_research.api import create_app
from brain_research.config import Settings
from brain_research.persistence.models import (
    AuditEventRecord,
    CandidateRecord,
    ResearchFindingRecord,
    RunRecord,
    SimulationRecord,
)
from brain_research.persistence.runtime import (
    create_runtime_engine,
    initialize_database,
    utc_now,
)


def test_serve_dashboard_html(tmp_path):
    """Test that GET / and GET /ui serve the HTML5 Quant Terminal Dashboard."""
    settings = Settings(database_url=f"sqlite:///{tmp_path / 'api.db'}")
    client = TestClient(create_app(settings))

    resp_root = client.get("/")
    assert resp_root.status_code == 200
    assert "text/html" in resp_root.headers["content-type"]
    assert "WorldQuant BRAIN" in resp_root.text
    assert "Mission Control" in resp_root.text
    assert "Live Pipeline Visualizer" in resp_root.text

    resp_ui = client.get("/ui")
    assert resp_ui.status_code == 200
    assert "text/html" in resp_ui.headers["content-type"]
    assert "Alpha Lab & Lineage Tree" in resp_ui.text


def test_get_system_stats_and_telemetry(tmp_path):
    """Test GET /api/stats and GET /api/telemetry for accurate system quotas."""
    settings = Settings(
        database_url=f"sqlite:///{tmp_path / 'api.db'}",
        emergency_stop_path=tmp_path / "stop",
        pause_path=tmp_path / "pause",
        policy_approval_path=tmp_path / "approved",
    )
    client = TestClient(create_app(settings))

    stats = client.get("/api/stats").json()
    assert stats["status"] == "IDLE"
    assert stats["emergency_stop"] is False
    assert stats["paused"] is False
    assert stats["policy_approval"] is False
    assert stats["daily_simulations_limit"] == settings.max_simulations_per_day
    assert stats["database_connected"] is True

    telemetry = client.get("/api/telemetry").json()
    assert telemetry["pass_yield_pct"] >= 0.0
    assert "total_runs" in telemetry
    assert "active_runs" in telemetry


def test_workflow_graph_endpoint(tmp_path):
    """Test GET /api/workflow/graph returns valid LangGraph DAG structure."""
    settings = Settings(database_url=f"sqlite:///{tmp_path / 'api.db'}")
    client = TestClient(create_app(settings))

    resp = client.get("/api/workflow/graph")
    assert resp.status_code == 200
    data = resp.json()
    assert "nodes" in data
    assert "edges" in data
    assert len(data["nodes"]) >= 17

    node_ids = {node["id"] for node in data["nodes"]}
    assert "load_policy" in node_ids
    assert "load_catalog" in node_ids
    assert "research_agent" in node_ids
    assert "research_manager" in node_ids
    assert "hypothesis_agent" in node_ids
    assert "planner_agent" in node_ids
    assert "expression_agent" in node_ids
    assert "static_validate" in node_ids
    assert "dedupe" in node_ids
    assert "browser_simulate" in node_ids
    assert "evaluate" in node_ids
    assert "analyze" in node_ids
    assert "research_decision" in node_ids
    assert "robustness_agent" in node_ids
    assert "promotion_agent" in node_ids
    assert "submit_preflight" in node_ids
    assert "browser_submit" in node_ids
    assert "reconcile" in node_ids
    assert "persist_memory" in node_ids

    # Check dashed feedback edges exist for mutation and hypothesis refinement
    feedback_edges = [e for e in data["edges"] if e.get("style") == "dashed"]
    assert len(feedback_edges) >= 2


def test_candidate_lineage_endpoints(tmp_path):
    """Test candidate lineage ancestry endpoints."""
    settings = Settings(database_url=f"sqlite:///{tmp_path / 'api.db'}")
    engine = create_runtime_engine(settings)
    initialize_database(engine)

    run_id = "run-lineage-test-1"
    now = utc_now()

    with Session(engine) as session, session.begin():
        session.add(
            RunRecord(
                run_id=run_id,
                status="COMPLETED",
                policy_version="policy-v1",
                state_json={"status": "COMPLETED"},
                created_at=now,
                updated_at=now,
            )
        )
        session.add(
            CandidateRecord(
                candidate_id="cand-v1",
                run_id=run_id,
                iteration_id="iter-1",
                expression="close / ts_mean(close, 20)",
                fingerprint="fp-1",
                status="EVALUATED",
                lineage=["cand-v1"],
                created_at=now,
            )
        )
        session.add(
            CandidateRecord(
                candidate_id="cand-v2",
                run_id=run_id,
                iteration_id="iter-2",
                expression="ts_rank(close / ts_mean(close, 20), 10)",
                fingerprint="fp-2",
                status="VALIDATED",
                lineage=["cand-v1", "cand-v2"],
                created_at=now,
            )
        )
        session.add(
            SimulationRecord(
                simulation_id="sim-v1",
                candidate_id="cand-v1",
                operation_key="op-sim-1",
                execution_mode="REAL",
                status="SUCCEEDED",
                settings={},
                metrics={"sharpe": 1.15, "fitness": 0.85, "turnover": 0.82},
                evidence_refs=[],
                result_json={},
                observed_at=now,
            )
        )
        session.add(
            SimulationRecord(
                simulation_id="sim-v2",
                candidate_id="cand-v2",
                operation_key="op-sim-2",
                execution_mode="REAL",
                status="SUCCEEDED",
                settings={},
                metrics={"sharpe": 1.88, "fitness": 1.65, "turnover": 0.28},
                evidence_refs=[],
                result_json={},
                observed_at=now,
            )
        )

    client = TestClient(create_app(settings))

    # Test list lineages
    lineages_resp = client.get(f"/api/runs/{run_id}/lineage")
    assert lineages_resp.status_code == 200
    lineage_data = lineages_resp.json()
    assert lineage_data["run_id"] == run_id
    assert lineage_data["total_candidates"] == 2

    # Test specific candidate lineage
    cand_resp = client.get(f"/api/runs/{run_id}/lineage/cand-v2")
    assert cand_resp.status_code == 200
    cand_data = cand_resp.json()
    assert cand_data["candidate_id"] == "cand-v2"
    assert len(cand_data["history"]) >= 2
    assert cand_data["history"][-1]["sharpe"] == 1.88
    assert cand_data["history"][-1]["fitness"] == 1.65


def test_research_memory_findings_endpoint(tmp_path):
    """Test GET /api/memory/findings for research lesson querying and filtering."""
    settings = Settings(database_url=f"sqlite:///{tmp_path / 'api.db'}")
    engine = create_runtime_engine(settings)
    initialize_database(engine)

    now = utc_now()
    with Session(engine) as session, session.begin():
        session.add(
            RunRecord(
                run_id="run-f1",
                status="COMPLETED",
                policy_version="policy-v1",
                state_json={},
                created_at=now,
                updated_at=now,
            )
        )
        session.add(
            ResearchFindingRecord(
                finding_id="find-custom-01",
                run_id="run-f1",
                hypothesis_id="hyp-momentum",
                conclusion="ts_decay_linear improves Sharpe and reduces Turnover",
                confidence=0.95,
                evidence_summary="Tested across 12 experiment cycles",
                finding_json={
                    "recommendation": "Use ts_decay_linear(expr, 10)",
                    "evidence_count": 12,
                },
                created_at=now,
            )
        )

    client = TestClient(create_app(settings))

    resp = client.get("/api/memory/findings?limit=10")
    assert resp.status_code == 200
    data = resp.json()
    assert data["total_findings"] >= 1
    assert any(f["finding_id"] == "find-custom-01" for f in data["findings"])

    # Test category / text filtering
    filtered_resp = client.get("/api/memory/findings?category=ts_decay_linear")
    assert filtered_resp.status_code == 200
    f_data = filtered_resp.json()
    assert len(f_data["findings"]) >= 1


def test_portfolio_summary_endpoint(tmp_path):
    """Test GET /api/portfolio/summary returns alphas and correlation matrix."""
    settings = Settings(database_url=f"sqlite:///{tmp_path / 'api.db'}")
    client = TestClient(create_app(settings))

    resp = client.get("/api/portfolio/summary")
    assert resp.status_code == 200
    data = resp.json()
    assert "total_alphas" in data
    assert "alphas" in data
    assert len(data["alphas"]) >= 1
    assert "correlation_matrix" in data
    assert "labels" in data["correlation_matrix"]
    assert "matrix" in data["correlation_matrix"]
    assert len(data["correlation_matrix"]["labels"]) == len(
        data["correlation_matrix"]["matrix"]
    )


def test_catalog_endpoints(tmp_path):
    """Test GET /api/catalog/summary, search, operators, and fields."""
    settings = Settings(database_url=f"sqlite:///{tmp_path / 'api.db'}")
    client = TestClient(create_app(settings))

    # Summary / Search
    resp_summary = client.get("/api/catalog/summary")
    assert resp_summary.status_code == 200
    data = resp_summary.json()
    assert data["total_operators"] >= 40
    assert data["total_fields"] >= 20

    # Operators filter
    resp_ops = client.get("/api/catalog/operators")
    assert resp_ops.status_code == 200
    ops_data = resp_ops.json()
    op_names = {op["name"] for op in ops_data["operators"]}
    assert "ts_rank" in op_names
    assert "ts_mean" in op_names
    assert "group_neutralize" in op_names
    assert "group_rank" in op_names

    # Fields filter
    resp_fields = client.get("/api/catalog/fields")
    assert resp_fields.status_code == 200
    fields_data = resp_fields.json()
    field_names = {f["name"] for f in fields_data["fields"]}
    assert "close" in field_names
    assert "volume" in field_names
    assert "subindustry" in field_names

    # Search with query
    resp_search = client.get("/api/catalog/search?query=rank")
    assert resp_search.status_code == 200
    s_data = resp_search.json()
    assert any("rank" in op["name"] for op in s_data["operators"])


def test_sse_stream_endpoint(tmp_path):
    """Test GET /api/runs/{run_id}/stream returns text/event-stream."""
    settings = Settings(database_url=f"sqlite:///{tmp_path / 'api.db'}")
    engine = create_runtime_engine(settings)
    initialize_database(engine)

    run_id = "run-sse-test"
    now = utc_now()

    with Session(engine) as session, session.begin():
        session.add(
            RunRecord(
                run_id=run_id,
                status="RUNNING",
                policy_version="policy-v1",
                state_json={},
                created_at=now,
                updated_at=now,
            )
        )
        session.add(
            AuditEventRecord(
                event_id="evt-1",
                run_id=run_id,
                node="browser_simulate",
                event_type="SIMULATION_COMPLETED",
                payload={"metrics": {"sharpe": 1.88}},
                occurred_at=now,
            )
        )

    client = TestClient(create_app(settings))

    with client.stream("GET", f"/api/runs/{run_id}/stream") as response:
        assert response.status_code == 200
        assert "text/event-stream" in response.headers["content-type"]
        chunks = []
        for line in response.iter_lines():
            if line:
                chunks.append(line)
            if len(chunks) >= 4:
                break

        full_stream = "\n".join(chunks)
        assert (
            "event: connected" in full_stream
            or "event: node_complete" in full_stream
            or "event: quota_update" in full_stream
        )
