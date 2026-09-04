"""Unit tests for Submission Enhancements: Submit 2-Step, Auth Session Renewal,
CorrelationFeedbackParser with Adaptive Sweeping, Fundamental Factor Taxonomy,
and SQLite Persistence Schema.
"""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

import httpx
import pytest
from pydantic import SecretStr

from brain_research.adapters.direct_api import BrainDirectApiAdapter
from brain_research.agents.alpha_agent import (
    FUNDAMENTAL_TAXONOMY,
    generate_taxonomy_expressions,
)
from brain_research.application.evaluator import CorrelationFeedbackParser
from brain_research.config import Settings
from brain_research.domain.alpha import default_catalog
from brain_research.domain.models import (
    SubmissionRecord,
    SubmissionRequest,
    SubmissionStatus,
)
from brain_research.persistence.runtime import (
    create_runtime_engine,
    initialize_database,
)
from brain_research.persistence.submissions import SqlAlchemySubmissionStore


def test_submit_2step_and_auth_renewal(tmp_path: Path) -> None:
    """Acceptance Criteria 1: Test Submit 2-Step flow with 30s delay handling (submit_delay_seconds=0)
    and cookie renewal retry on HTTP 403.
    """
    submit_calls: list[str] = []
    headers_seen: list[str] = []

    def mock_handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if request.method == "POST" and path == "/alphas/alpha-2step-100/submit":
            submit_calls.append(path)
            cookie = request.headers.get("Cookie", "")
            headers_seen.append(cookie)
            if len(submit_calls) == 1:
                # Step 1 response: initial check initialized
                return httpx.Response(200, json={"status": "CHECKING", "stage": "IS"})
            elif len(submit_calls) == 2 and "expired_token" in cookie:
                # Step 2 hit 403 auth error
                return httpx.Response(401, json={"message": "Unauthorized"})
            elif "renewed_token" in cookie:
                # Step 2 retry after auth renewal
                return httpx.Response(200, json={"status": "SUBMITTED", "stage": "OS"})

        if request.method == "POST" and path.endswith("/authentication"):
            return httpx.Response(
                201,
                json={"id": "user-100"},
                headers={"Set-Cookie": "t=renewed_token; Path=/"},
            )

        if request.method == "GET" and path == "/alphas/alpha-2step-100":
            return httpx.Response(
                200,
                json={
                    "id": "alpha-2step-100",
                    "status": "ACTIVE",
                    "stage": "OS",
                    "dateSubmitted": "2026-08-31T12:00:00Z",
                    "is": {
                        "sharpe": 2.1,
                        "fitness": 1.5,
                        "turnover": 0.25,
                        "returns": 0.18,
                    },
                },
            )
        return httpx.Response(404)

    client = httpx.Client(transport=httpx.MockTransport(mock_handler))
    settings = Settings(
        wqb_adapter_mode="direct_api",
        wqb_browser_automation_enabled=True,
        wqb_email=SecretStr("user@worldquant.com"),
        wqb_password=SecretStr("pass123"),
        wqb_cookie_string=SecretStr("t=expired_token"),
        emergency_stop_path=tmp_path / "stop",
        pause_path=tmp_path / "pause",
        artifact_root=tmp_path / "artifacts",
    )

    adapter = BrainDirectApiAdapter(
        settings,
        http_client=client,
        submit_delay_seconds=0.0,  # Fast execution in unit test
    )

    req = SubmissionRequest(
        operation_key="op-submit-2step",
        candidate_id="cand-2step-1",
        candidate_fingerprint="fp-2step-1",
        policy_version="v1.0",
        evidence_refs=["ref-1"],
        alpha_id="alpha-2step-100",
        expression="ts_decay_linear(group_rank(close, subindustry), 10)",
    )

    rec = adapter.submit(req)

    assert rec.status == SubmissionStatus.SUCCEEDED
    assert rec.external_id == "alpha-2step-100"
    assert rec.alpha_id == "alpha-2step-100"
    assert rec.stage == "OS"
    assert rec.sharpe == pytest.approx(2.1)
    assert rec.fitness == pytest.approx(1.5)
    assert rec.turnover == pytest.approx(0.25)
    assert rec.returns == pytest.approx(0.18)
    assert len(submit_calls) == 3  # Step 1, Step 2 (failed 401), Step 2 (renewed)


def test_correlation_feedback_parser_and_adaptive_sweeps() -> None:
    """Acceptance Criteria 2: Test CorrelationFeedbackParser response parsing and adaptive sweeps suggestion."""
    resp_403 = {
        "status": "FAIL",
        "is": {"checks": [{"name": "SELF_CORRELATION", "result": "FAIL"}]},
        "selfCorrelated": {
            "records": [
                {
                    "id": "OS_ALPHA_001",
                    "correlation": 0.78,
                    "sharpe": 1.6,
                    "fitness": 1.1,
                },
                {
                    "id": "OS_ALPHA_002",
                    "correlation": 0.72,
                    "sharpe": 1.4,
                    "fitness": 1.0,
                },
            ]
        },
    }

    feedback = CorrelationFeedbackParser.parse_submit_response(
        alpha_id="alpha_cand_001",
        status_code=403,
        response_json=resp_403,
        expression="divide(operating_income, cap)",
    )

    assert feedback is not None
    assert feedback.alpha_id == "alpha_cand_001"
    assert feedback.failed_check == "SELF_CORRELATION"
    assert feedback.max_correlation == pytest.approx(0.78)
    assert len(feedback.correlated_records) == 2
    assert "OS_ALPHA_001" in feedback.correlated_alpha_ids
    assert "OS_ALPHA_002" in feedback.correlated_alpha_ids
    assert "cap" in feedback.detected_toxic_denominators
    assert feedback.raw_json == resp_403

    # Test Adaptive Sweeping suggestions
    configs = CorrelationFeedbackParser.suggest_adaptive_sweeps(
        settings={"decay": 5, "neutralization": "SUBINDUSTRY"},
        sharpe=1.65,
        fitness=1.30,
    )

    assert len(configs) > 0
    assert any(c["decay"] == 15 for c in configs)
    assert any(c["decay"] == 35 for c in configs)
    assert any(c["neutralization"] == "INDUSTRY" for c in configs)

    # Test rejection when Sharpe/Fitness criteria are not met
    poor_configs = CorrelationFeedbackParser.suggest_adaptive_sweeps(
        settings={"decay": 5, "neutralization": "SUBINDUSTRY"},
        sharpe=1.0,  # Below 1.25 threshold
        fitness=0.8,
    )
    assert len(poor_configs) == 0


def test_fundamental_factor_taxonomy_diversity() -> None:
    """Acceptance Criteria 3: Test Fundamental Factor Taxonomy rules and candidate diversification."""
    assert "leverage_assets" in FUNDAMENTAL_TAXONOMY
    assert "cashflow_profit" in FUNDAMENTAL_TAXONOMY
    assert "efficiency_turnover" in FUNDAMENTAL_TAXONOMY

    assert len(FUNDAMENTAL_TAXONOMY["leverage_assets"]) >= 3
    assert len(FUNDAMENTAL_TAXONOMY["cashflow_profit"]) >= 4
    assert len(FUNDAMENTAL_TAXONOMY["efficiency_turnover"]) >= 3

    taxonomy_exprs = generate_taxonomy_expressions(default_catalog())
    assert len(taxonomy_exprs) > 0

    # Verify expressions contain ratios from all 3 groups
    has_leverage = any("liabilities" in expr or "working_capital" in expr for expr in taxonomy_exprs)
    has_cashflow = any("capex" in expr or "ebitda" in expr or "gross_profit" in expr for expr in taxonomy_exprs)
    has_efficiency = any("inventory" in expr or "sales" in expr for expr in taxonomy_exprs)

    assert has_leverage
    assert has_cashflow
    assert has_efficiency

    # Verify combination with short-term price dispersion signal
    assert any("subtract(open, close)" in expr for expr in taxonomy_exprs)


def test_sqlite_persistence_submission_operations(tmp_path: Path) -> None:
    """Acceptance Criteria 4: Test SQLite database persistence for submission_operations schema."""
    engine = create_runtime_engine(
        Settings(
            database_url=f"sqlite:///{tmp_path}/test_submissions.db",
            emergency_stop_path=tmp_path / "stop",
        )
    )
    initialize_database(engine)
    store = SqlAlchemySubmissionStore(engine)

    rec = SubmissionRecord(
        operation_key="op-db-test-1",
        candidate_id="cand-db-1",
        candidate_fingerprint="fp-db-1",
        request_hash="reqhash-db-1",
        status=SubmissionStatus.SUCCEEDED,
        external_id="alpha-os-555",
        alpha_id="alpha-os-555",
        stage="OS",
        date_submitted=datetime.now(timezone.utc),
        sharpe=2.45,
        fitness=1.85,
        turnover=0.15,
        returns=0.22,
        expression="ts_decay_linear(group_rank(roe, subindustry), 15)",
    )

    created_rec, is_new = store.create_pending(rec)
    assert is_new
    assert created_rec.operation_key == "op-db-test-1"

    fetched = store.get("op-db-test-1")
    assert fetched is not None
    assert fetched.alpha_id == "alpha-os-555"
    assert fetched.stage == "OS"
    assert fetched.sharpe == pytest.approx(2.45)
    assert fetched.fitness == pytest.approx(1.85)
    assert fetched.turnover == pytest.approx(0.15)
    assert fetched.returns == pytest.approx(0.22)
    assert fetched.expression == "ts_decay_linear(group_rank(roe, subindustry), 15)"

    # Test update with additional metrics
    updated = store.update(
        "op-db-test-1",
        status=SubmissionStatus.SUCCEEDED,
        alpha_id="alpha-os-555",
        stage="OS",
        sharpe=2.50,
        fitness=1.90,
    )
    assert updated.sharpe == pytest.approx(2.50)
    assert updated.fitness == pytest.approx(1.90)

    # Test query by alpha_id
    by_alpha = store.get_by_alpha_id("alpha-os-555")
    assert by_alpha is not None
    assert by_alpha.operation_key == "op-db-test-1"

    # Test list_submitted / get_submitted_alphas
    submitted_list = store.list_submitted()
    assert len(submitted_list) == 1
    assert submitted_list[0].alpha_id == "alpha-os-555"
    assert submitted_list[0].stage == "OS"


def test_direct_api_check_candidate_decorrelation(tmp_path: Path) -> None:
    """Requirement 2 & 3: Test direct API candidate decorrelation against submitted store / reconciliation data."""
    engine = create_runtime_engine(
        Settings(
            database_url=f"sqlite:///{tmp_path}/test_direct_decorr.db",
            emergency_stop_path=tmp_path / "stop",
        )
    )
    initialize_database(engine)
    sub_store = SqlAlchemySubmissionStore(engine)

    # Insert a submitted record with PnL / returns metrics into store
    rec = SubmissionRecord(
        operation_key="op-submitted-17",
        candidate_id="cand-17",
        candidate_fingerprint="fp-17",
        request_hash="reqhash-17",
        status=SubmissionStatus.SUCCEEDED,
        external_id="OS_ALPHA_17",
        alpha_id="OS_ALPHA_17",
        stage="OS",
        date_submitted=datetime.now(timezone.utc),
        sharpe=2.1,
        fitness=1.6,
        turnover=0.2,
        returns=0.25,
        expression="rank(close)",
    )
    sub_store.create_pending(rec)

    settings = Settings(
        wqb_adapter_mode="direct_api",
        emergency_stop_path=tmp_path / "stop",
        pause_path=tmp_path / "pause",
        artifact_root=tmp_path / "artifacts",
    )
    adapter = BrainDirectApiAdapter(settings, submission_store=sub_store)

    submitted_known = adapter.get_known_submitted_alphas()
    assert len(submitted_known) == 1
    assert submitted_known[0].alpha_id == "OS_ALPHA_17"
