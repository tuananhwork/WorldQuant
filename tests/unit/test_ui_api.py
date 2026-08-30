"""Unit and integration tests for the UI Dashboard API & SSE Stream."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from brain_research.api import create_app
from brain_research.config import Settings
from brain_research.domain.models import RunStatus
from brain_research.graph.state import GraphStateModel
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

STATIC_UI_HTML_PATH = (
    Path(__file__).parent.parent.parent / "src" / "brain_research" / "ui" / "index.html"
)


def _get_static_ui_html(fallback_text: str = "") -> str:
    if STATIC_UI_HTML_PATH.exists():
        return STATIC_UI_HTML_PATH.read_text(encoding="utf-8")
    return fallback_text


def test_serve_dashboard_html(tmp_path):
    """Test that GET / and GET /ui serve the HTML5 Quant Terminal Dashboard."""
    settings = Settings(database_url=f"sqlite:///{tmp_path / 'api.db'}")
    client = TestClient(create_app(settings))

    resp_root = client.get("/")
    assert resp_root.status_code == 200
    assert "text/html" in resp_root.headers["content-type"]
    assert resp_root.text.lower().startswith("<!doctype html>")
    assert "import os" not in resp_root.text
    assert "WorldQuant BRAIN" in resp_root.text

    resp_ui = client.get("/ui")
    assert resp_ui.status_code == 200
    assert "text/html" in resp_ui.headers["content-type"]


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

    # Test category / text filtering across hypothesis_id, finding_id, conclusion
    filtered_resp = client.get("/api/memory/findings?category=ts_decay_linear")
    assert filtered_resp.status_code == 200
    f_data = filtered_resp.json()
    assert len(f_data["findings"]) >= 1

    hyp_resp = client.get("/api/memory/findings?category=HYP-MOMENTUM")
    assert hyp_resp.status_code == 200
    assert len(hyp_resp.json()["findings"]) >= 1

    find_resp = client.get("/api/memory/findings?category=find-custom-01")
    assert find_resp.status_code == 200
    assert len(find_resp.json()["findings"]) >= 1


def test_portfolio_summary_endpoint(tmp_path):
    """Test GET /api/portfolio/summary returns alphas and correlation matrix."""
    settings = Settings(database_url=f"sqlite:///{tmp_path / 'api.db'}")
    client = TestClient(create_app(settings))

    resp = client.get("/api/portfolio/summary")
    assert resp.status_code == 200
    data = resp.json()
    assert "total_alphas" in data
    assert "alphas" in data
    assert isinstance(data["alphas"], list)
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

    # Search with query across signature, example, and category
    resp_search = client.get("/api/catalog/search?query=rank")
    assert resp_search.status_code == 200
    s_data = resp_search.json()
    assert any("rank" in op["name"] for op in s_data["operators"])

    # Search with signature query and uppercase case-insensitivity
    sig_search = client.get("/api/catalog/search?query=TS_RANK(X, D)")
    assert sig_search.status_code == 200
    assert any(op["name"] == "ts_rank" for op in sig_search.json()["operators"])

    # Operators endpoint with query parameter
    ops_filtered = client.get("/api/catalog/operators?query=decay")
    assert ops_filtered.status_code == 200
    assert any(
        op["name"] == "ts_decay_linear" for op in ops_filtered.json()["operators"]
    )

    # Fields endpoint with query parameter
    fields_filtered = client.get("/api/catalog/fields?query=close")
    assert fields_filtered.status_code == 200
    assert any(f["name"] == "close" for f in fields_filtered.json()["fields"])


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


def test_audit_events_endpoint(tmp_path):
    """Test GET /api/events returns audit events ledger."""
    settings = Settings(database_url=f"sqlite:///{tmp_path / 'api.db'}")
    engine = create_runtime_engine(settings)
    initialize_database(engine)

    run_id = "run-events-test"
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
                event_id="evt-e1",
                run_id=run_id,
                node="browser_simulate",
                event_type="SIMULATION_COMPLETED",
                payload={"sharpe": 1.88},
                occurred_at=now,
            )
        )

    client = TestClient(create_app(settings))
    resp = client.get("/api/events")
    assert resp.status_code == 200
    data = resp.json()
    assert "total_events" in data
    assert "events" in data
    assert data["total_events"] == 1
    assert data["events"][0]["event_id"] == "evt-e1"
    assert data["events"][0]["node"] == "browser_simulate"

    # Test filtering by run_id
    filtered = client.get(f"/api/events?run_id={run_id}").json()
    assert filtered["total_events"] == 1

    empty_filtered = client.get("/api/events?run_id=nonexistent").json()
    assert empty_filtered["total_events"] == 0


def test_tab_knowledge_ui_structure_and_handlers(tmp_path):
    """Test Tab 4 DOM elements, search inputs, and JS handlers."""
    settings = Settings(database_url=f"sqlite:///{tmp_path / 'api.db'}")
    client = TestClient(create_app(settings))

    resp = client.get("/")
    assert resp.status_code == 200
    static_path = (
        Path(__file__).parent.parent.parent
        / "src"
        / "brain_research"
        / "ui"
        / "index.html"
    )
    html = (
        static_path.read_text(encoding="utf-8") if static_path.exists() else resp.text
    )

    # Tab 4 panel and containers
    assert 'id="tab-knowledge"' in html
    assert 'id="findings-table-body"' in html
    assert 'id="catalog-items-grid"' in html

    # Input elements and handlers
    assert 'id="findings-search-input"' in html
    assert 'onkeyup="filterFindings(this.value)"' in html
    assert 'oninput="filterFindings(this.value)"' in html

    assert 'id="catalog-search-input"' in html
    assert 'onkeyup="filterCatalogItems(this.value)"' in html
    assert 'oninput="filterCatalogItems(this.value)"' in html

    # Buttons for view switching
    assert 'id="cat-btn-operators"' in html
    assert 'id="cat-btn-fields"' in html
    assert "switchCatalogView('operators')" in html
    assert "switchCatalogView('fields')" in html

    # JS Controller functions
    assert "function fetchFindingsData()" in html
    assert "function renderFindingsTable(findings)" in html
    assert "function filterFindings(query)" in html
    assert "function fetchCatalogData()" in html
    assert "function switchCatalogView(view)" in html
    assert "function renderCatalogItems(customItems)" in html
    assert "function filterCatalogItems(query)" in html
    assert "escapeHTML" in html


def test_tab_alpha_lab_ui_structure_and_handlers(tmp_path):
    """Test Tab 2 DOM elements, lineage endpoints, and JS handlers."""
    settings = Settings(database_url=f"sqlite:///{tmp_path / 'api.db'}")
    engine = create_runtime_engine(settings)
    initialize_database(engine)

    run_id = "run-tab2-test"
    now = utc_now()

    with Session(engine) as session, session.begin():
        session.add(
            RunRecord(
                run_id=run_id,
                status="COMPLETED",
                policy_version="policy-v1",
                state_json={},
                created_at=now,
                updated_at=now,
            )
        )
        session.add(
            CandidateRecord(
                candidate_id="cand-null-metrics",
                run_id=run_id,
                iteration_id="iter-1",
                expression="close / ts_mean(close, 10)",
                fingerprint="fp-null",
                status="EVALUATED",
                lineage=["cand-null-metrics"],
                created_at=now,
            )
        )
        session.add(
            SimulationRecord(
                simulation_id="sim-null",
                candidate_id="cand-null-metrics",
                operation_key="op-null",
                execution_mode="REAL",
                status="SUCCEEDED",
                settings={},
                metrics={"sharpe": None, "fitness": None, "turnover": None},
                evidence_refs=[],
                result_json={},
                observed_at=now,
            )
        )

    client = TestClient(create_app(settings))

    # Check dashboard HTML structure
    resp = client.get("/")
    assert resp.status_code == 200
    static_path = (
        Path(__file__).parent.parent.parent
        / "src"
        / "brain_research"
        / "ui"
        / "index.html"
    )
    html = (
        static_path.read_text(encoding="utf-8") if static_path.exists() else resp.text
    )

    assert 'id="tab-alpha-lab"' in html
    assert 'id="lineage-candidate-select"' in html
    assert 'id="candidate-lineage-container"' in html
    assert 'id="lineage-timeline"' in html
    assert 'id="expression-ast-highlighted"' in html
    assert 'id="highlighted-expr-box"' in html
    assert 'id="candidate-metrics-badges"' in html
    assert 'id="diff-sharpe-delta"' in html
    assert 'id="diff-fitness-delta"' in html
    assert 'id="diff-turnover-delta"' in html
    assert 'id="diff-strategy-note"' in html

    assert "function loadCandidateLineage(" in html
    assert "function renderLineageTimeline(" in html
    assert "function renderExpressionSyntax(" in html
    assert "function renderMutationDiff(" in html
    assert "function copyHighlightedExpr(" in html

    assert "window.loadCandidateLineage = loadCandidateLineage;" in html
    assert "window.copyHighlightedExpr = copyHighlightedExpr;" in html

    # Check lineage API with candidate having None simulation metrics
    lineage_resp = client.get(f"/api/runs/{run_id}/lineage/cand-null-metrics")
    assert lineage_resp.status_code == 200
    data = lineage_resp.json()
    assert data["candidate_id"] == "cand-null-metrics"
    assert len(data["history"]) > 0
    step = data["history"][0]
    assert isinstance(step["sharpe"], (int, float))
    assert isinstance(step["fitness"], (int, float))
    assert isinstance(step["turnover"], (int, float))


def test_tab_history_ui_structure_and_api_endpoints(tmp_path):
    """Test Tab 5 history UI structure, JS controllers, and API endpoints."""
    settings = Settings(database_url=f"sqlite:///{tmp_path / 'api.db'}")
    engine = create_runtime_engine(settings)
    initialize_database(engine)

    now = utc_now()
    run_id = "run-history-test-1"

    with Session(engine) as session, session.begin():
        session.add(
            RunRecord(
                run_id=run_id,
                status="COMPLETED",
                policy_version="policy-v1.0",
                state_json={"status": "COMPLETED"},
                created_at=now,
                updated_at=now,
            )
        )

    client = TestClient(create_app(settings))

    # 1. Test GET /api/runs and GET /api/runs?limit=...
    runs_resp = client.get("/api/runs")
    assert runs_resp.status_code == 200
    runs_data = runs_resp.json()
    assert "runs" in runs_data
    assert len(runs_data["runs"]) >= 1
    assert runs_data["runs"][0]["run_id"] == run_id
    assert runs_data["runs"][0]["status"] == "COMPLETED"

    runs_limit_resp = client.get("/api/runs?limit=1")
    assert runs_limit_resp.status_code == 200
    assert len(runs_limit_resp.json()["runs"]) == 1

    # 2. Test GET /api/runs/{run_id} & 404 handler
    get_run_resp = client.get(f"/api/runs/{run_id}")
    assert get_run_resp.status_code == 200
    get_run_data = get_run_resp.json()
    assert get_run_data["run_id"] == run_id
    assert get_run_data["status"] == "COMPLETED"
    assert "created_at" in get_run_data

    get_404_resp = client.get("/api/runs/nonexistent-run-id")
    assert get_404_resp.status_code == 404

    # 3. Test POST /api/runs and POST /api/runs/start with mocked AutonomousRunService
    with patch("brain_research.api.AutonomousRunService") as mock_service_cls:
        mock_service = MagicMock()
        mock_service_cls.return_value = mock_service
        mock_service.run_once.side_effect = lambda source_uris=None, run_id=None: (
            GraphStateModel(
                run_id=run_id or "run-mock",
                status=RunStatus.COMPLETED,
                current_node="persist_memory",
            )
        )
        mock_service.run_loop.side_effect = (
            lambda source_uris=None, run_id=None, max_iterations=None: [
                GraphStateModel(
                    run_id=run_id or "run-loop-mock",
                    status=RunStatus.COMPLETED,
                    current_node="persist_memory",
                )
            ]
        )

        post_run_resp = client.post(
            "/api/runs", json={"run_id": "run-post-test", "source_uris": []}
        )
        assert post_run_resp.status_code == 200
        assert post_run_resp.json()["run_id"] == "run-post-test"

        post_start_resp = client.post(
            "/api/runs/start", json={"run_id": "run-start-test", "loop": False}
        )
        assert post_start_resp.status_code == 200
        assert post_start_resp.json()["run_id"] == "run-start-test"

    # Validation failure (e.g. max_iterations out of bounds)
    invalid_resp = client.post(
        "/api/runs/start", json={"loop": True, "max_iterations": -1}
    )
    assert invalid_resp.status_code == 422

    # Validation failure (e.g. max_iterations out of bounds)
    invalid_resp = client.post(
        "/api/runs/start", json={"loop": True, "max_iterations": -1}
    )
    assert invalid_resp.status_code == 422

    # 4. Check HTML structure for Tab 5 and JS functions
    html_resp = client.get("/")
    assert html_resp.status_code == 200
    html = _get_static_ui_html(html_resp.text)

    assert 'id="tab-history"' in html
    assert 'id="runs-table-body"' in html
    assert 'id="modal-new-run"' in html
    assert 'id="runs-history-limit"' in html
    assert 'id="runs-count-badge"' in html
    assert 'id="input-run-id"' in html
    assert 'id="input-max-iterations"' in html
    assert 'id="input-source-uris"' in html
    assert 'id="btn-submit-run"' in html

    assert "function loadRunsHistory()" in html
    assert "function inspectRun(" in html
    assert "function openRunModal()" in html
    assert "function closeRunModal()" in html
    assert "function submitNewRun()" in html
    assert "function copyAuditHash()" in html
    assert "function copyJson(" in html
    assert "function getRunStatusBadgeClass(" in html

    assert "window.loadRunsHistory = loadRunsHistory;" in html
    assert "window.inspectRun = inspectRun;" in html
    assert "window.openRunModal = openRunModal;" in html
    assert "window.closeRunModal = closeRunModal;" in html
    assert "window.submitNewRun = submitNewRun;" in html
    assert "window.copyAuditHash = copyAuditHash;" in html
    assert "window.copyJson = copyJson;" in html


def test_tab_analytics_ui_structure_and_portfolio_summary_robustness(tmp_path):
    """Test Tab 3 analytics structure, JS functions, and API robustness."""
    settings = Settings(database_url=f"sqlite:///{tmp_path / 'api.db'}")
    engine = create_runtime_engine(settings)
    initialize_database(engine)

    run_id = "run-tab3-analytics-test"
    now = utc_now()

    # Seed database with a candidate that has null/NaN metrics
    with Session(engine) as session, session.begin():
        session.add(
            RunRecord(
                run_id=run_id,
                status="COMPLETED",
                policy_version="policy-v1.0",
                state_json={},
                created_at=now,
                updated_at=now,
            )
        )
        session.add(
            CandidateRecord(
                candidate_id="cand-analytics-null",
                run_id=run_id,
                iteration_id="iter-1",
                expression="group_rank(close, sector)",
                fingerprint="fp-analytics-null",
                status="VALIDATED",
                lineage=["cand-analytics-null"],
                created_at=now,
            )
        )
        session.add(
            SimulationRecord(
                simulation_id="sim-analytics-null",
                candidate_id="cand-analytics-null",
                operation_key="op-analytics-null",
                execution_mode="REAL",
                status="SUCCEEDED",
                settings={},
                metrics={"sharpe": None, "fitness": None, "turnover": None},
                evidence_refs=[],
                result_json={},
                observed_at=now,
            )
        )

    client = TestClient(create_app(settings))

    # 1. Verify /api/portfolio/summary output with null-metric candidate
    resp = client.get("/api/portfolio/summary")
    assert resp.status_code == 200
    data = resp.json()

    assert data["total_alphas"] >= 1
    assert "portfolio_sharpe" in data
    assert "portfolio_fitness" in data
    assert "portfolio_turnover" in data
    assert "max_drawdown" in data
    assert "annualized_return" in data

    # Verify no nulls or NaNs in output metrics
    assert isinstance(data["portfolio_sharpe"], (int, float))
    assert isinstance(data["portfolio_fitness"], (int, float))
    assert isinstance(data["portfolio_turnover"], (int, float))

    for alpha in data["alphas"]:
        assert isinstance(alpha["sharpe"], (int, float))
        assert isinstance(alpha["fitness"], (int, float))
        assert isinstance(alpha["turnover"], (int, float))

    assert "correlation_matrix" in data
    assert len(data["correlation_matrix"]["labels"]) == len(
        data["correlation_matrix"]["matrix"]
    )

    # 2. Check HTML structure for Tab 3 analytics elements & JS functions
    html_resp = client.get("/")
    assert html_resp.status_code == 200
    html = _get_static_ui_html(html_resp.text)

    assert 'id="tab-analytics"' in html
    assert 'id="chart-pnl"' in html
    assert 'id="chart-radar"' in html
    assert 'id="chart-heatmap"' in html

    # Metric card IDs
    assert 'id="metric-portfolio-sharpe"' in html
    assert 'id="metric-portfolio-fitness"' in html
    assert 'id="metric-annualized-return"' in html
    assert 'id="metric-portfolio-turnover"' in html
    assert 'id="metric-max-drawdown"' in html
    assert 'id="metric-avg-margin"' in html

    # Refresh button
    assert 'onclick="refreshPortfolioData()"' in html

    # JS functions
    assert "function initCharts()" in html
    assert "function resizeCharts()" in html
    assert "async function fetchPortfolioData()" in html
    assert "refreshPortfolioData" in html
    assert "function rebuildChartsForTheme()" in html
    assert "echarts.getInstanceByDom(" in html
    assert "window.refreshPortfolioData = refreshPortfolioData;" in html
