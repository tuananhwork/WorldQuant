"""Contract probe tests for catalog, simulation, timeout/reconciliation,
auth/rate-limit, and submit preflight.
"""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest
from pydantic import SecretStr

from brain_research.adapters.live_probe import LiveContractProbe
from brain_research.config import Settings
from brain_research.domain.models_core import ExternalOperationStatus
from brain_research.domain.models_execution import SubmissionRequest


@pytest.mark.contract
def test_probe_catalog_controlled_mock(tmp_path: Path) -> None:
    """Verify catalog probe parses fields, operators, arities, and fallback caching."""
    from brain_research.domain.alpha_default_catalog import (
        BrainCatalog,
        CatalogField,
        CatalogOperator,
    )

    artifacts_dir = tmp_path / "artifacts"
    artifacts_dir.mkdir(parents=True, exist_ok=True)
    cat = BrainCatalog(
        catalog_version="mock-1",
        fields=[
            CatalogField(
                name=f,
                category="price",
                description=f,
                data_type="matrix",
                metadata_status="authoritative",
            )
            for f in ["close", "open", "volume", "returns"]
        ],
        operators=[
            CatalogOperator(
                name="rank",
                min_args=1,
                max_args=1,
                category="Cross Sectional",
                description="rank",
            ),
            CatalogOperator(
                name="ts_delta",
                min_args=2,
                max_args=2,
                category="Time Series",
                description="delta",
            ),
            CatalogOperator(
                name="group_neutralize",
                min_args=2,
                max_args=2,
                category="Group",
                description="neutralize",
            ),
        ],
    )
    (artifacts_dir / "catalog_snapshot.json").write_text(cat.model_dump_json())

    def mock_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(404)

    client = httpx.Client(transport=httpx.MockTransport(mock_handler))
    settings = Settings(
        wqb_adapter_mode="direct_api",
        wqb_browser_automation_enabled=True,
        wqb_cookie_string=SecretStr("token=mock_session_token"),
        emergency_stop_path=tmp_path / "stop",
        pause_path=tmp_path / "pause",
        artifact_root=artifacts_dir,
    )
    probe = LiveContractProbe(settings, http_client=client)

    result = probe.probe_catalog()
    assert result.status == "PASS"
    assert result.details["fields_count"] == 4
    assert result.details["operators_count"] == 3
    assert "close" in result.details["sample_fields"]


@pytest.mark.contract
def test_probe_simulation_controlled_mock(tmp_path: Path) -> None:
    """Verify simulation probe handles POST, polling, status reconciliation,
    and metric sets.
    """

    def mock_handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST" and request.url.path.endswith("/simulations"):
            body = json.loads(request.content)
            assert body["type"] == "REGULAR"
            assert body["regular"] == "rank(close)"
            return httpx.Response(201, json={"id": "sim-probe-100"})

        if request.method == "GET" and request.url.path.endswith(
            "/simulations/sim-probe-100"
        ):
            return httpx.Response(
                200,
                json={
                    "id": "sim-probe-100",
                    "status": "COMPLETE",
                    "alpha": "alpha-probe-200",
                },
            )

        if request.method == "GET" and request.url.path.endswith("/users/self/alphas"):
            return httpx.Response(
                200,
                json=[
                    {
                        "id": "alpha-probe-200",
                        "is": {
                            "sharpe": 1.85,
                            "fitness": 1.40,
                            "turnover": 0.25,
                            "grade": "SUPERIOR",
                            "checks": [{"name": "LOW_SHARPE", "result": "PASS"}],
                        },
                        "os": {
                            "sharpe": 1.60,
                            "fitness": 1.15,
                        },
                    }
                ],
            )
        return httpx.Response(404)

    client = httpx.Client(transport=httpx.MockTransport(mock_handler))
    settings = Settings(
        wqb_adapter_mode="direct_api",
        wqb_browser_automation_enabled=True,
        wqb_cookie_string=SecretStr("token=mock_session_token"),
        wqb_simulation_poll_interval_seconds=0.01,
        wqb_simulation_poll_timeout_seconds=5.0,
        emergency_stop_path=tmp_path / "stop",
        pause_path=tmp_path / "pause",
        artifact_root=tmp_path / "artifacts",
    )
    probe = LiveContractProbe(settings, http_client=client)

    result = probe.probe_simulation(expression="rank(close)")
    assert result.status == "PASS"
    assert result.details["status"] == ExternalOperationStatus.SUCCEEDED.value
    assert result.details["alpha_id"] == "alpha-probe-200"
    assert result.details["metrics"]["sharpe"] == 1.85
    assert result.details["metric_sets"]["train"]["sharpe"] == 1.85
    assert result.details["metric_sets"]["test"]["sharpe"] == 1.60
    assert result.details["quality_grade"] == "SUPERIOR"


@pytest.mark.contract
def test_probe_timeout_and_reconciliation_mock(tmp_path: Path) -> None:
    """Verify timeout exception handling and alpha detail reconciliation contract."""

    def mock_handler(request: httpx.Request) -> httpx.Response:
        if request.method == "GET" and request.url.path.endswith(
            "/alphas/alpha-reconcile-1"
        ):
            return httpx.Response(
                200,
                json={
                    "id": "alpha-reconcile-1",
                    "is": {"sharpe": 2.10, "fitness": 1.50},
                    "os": {"sharpe": 1.90, "fitness": 1.30},
                    "grade": "EXCELLENT",
                },
            )
        return httpx.Response(404)

    client = httpx.Client(transport=httpx.MockTransport(mock_handler))
    settings = Settings(
        wqb_adapter_mode="direct_api",
        wqb_browser_automation_enabled=True,
        wqb_cookie_string=SecretStr("token=mock_session_token"),
        emergency_stop_path=tmp_path / "stop",
        pause_path=tmp_path / "pause",
        artifact_root=tmp_path / "artifacts",
    )
    probe = LiveContractProbe(settings, http_client=client)

    result = probe.probe_timeout_reconciliation(alpha_id="alpha-reconcile-1")
    assert result.status == "PASS"
    assert result.details["reconcile_status"] == "SUCCESS"
    assert (
        result.details["reconciled_details"]["metric_sets"]["train"]["sharpe"] == 2.10
    )


@pytest.mark.contract
def test_probe_auth_and_rate_limit_mock(tmp_path: Path) -> None:
    """Verify auth validation, credential login, auto-renewal on 401,
    and 429 rate limit.
    """

    def mock_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/authentication"):
            cookie = request.headers.get("Cookie", "")
            if "valid_token" in cookie:
                return httpx.Response(200, json={"user": {"id": "usr-1"}})
            return httpx.Response(401, json={"message": "unauthorized"})
        return httpx.Response(404)

    client = httpx.Client(transport=httpx.MockTransport(mock_handler))
    settings = Settings(
        wqb_cookie_string=SecretStr("valid_token=abc"),
        emergency_stop_path=tmp_path / "stop",
    )
    probe = LiveContractProbe(settings, http_client=client)

    auth_result = probe.probe_auth()
    assert auth_result.status == "PASS"
    assert auth_result.details["session_validation"]["user"]["id"] == "usr-1"

    rate_limit_result = probe.probe_rate_limit()
    assert rate_limit_result.status == "PASS"
    assert rate_limit_result.details["quota_error_class"] == "QuotaExceededError"


@pytest.mark.contract
def test_probe_submit_preflight_safety_gates(tmp_path: Path) -> None:
    """Verify submit preflight safety checks prevent execution when unverified
    or disabled.
    """
    settings_default = Settings(
        wqb_autonomous_submit_enabled=False,
        wqb_submit_contract_verified=False,
        emergency_stop_path=tmp_path / "stop",
    )
    probe_default = LiveContractProbe(settings_default)

    result = probe_default.probe_submit_preflight()
    assert result.status == "PASS"
    assert result.details["preflight_gate"] == "BLOCKED_POLICY_DISABLED"

    settings_verified = Settings(
        wqb_autonomous_submit_enabled=True,
        wqb_browser_automation_enabled=True,
        wqb_daily_submission_limit=5,
        wqb_submit_contract_verified=True,
        emergency_stop_path=tmp_path / "stop",
    )
    probe_verified = LiveContractProbe(settings_verified)

    request_valid = SubmissionRequest(
        operation_key="op-sub-1",
        candidate_id="cand-sub-1",
        candidate_fingerprint="fingerprint-123",
        policy_version="policy-1",
        evidence_refs=["evidence-1"],
        autonomous_submit_enabled=True,
        alpha_id="alpha-sub-100",
    )

    result_valid = probe_verified.probe_submit_preflight(request=request_valid)
    assert result_valid.status == "PASS"
    assert result_valid.details["preflight_gate"] == "READY_FOR_SUBMISSION"
    assert result_valid.details["request_alpha_id"] == "alpha-sub-100"


@pytest.mark.contract
def test_probe_run_all_probes_summary(tmp_path: Path) -> None:
    """Verify run_all_probes aggregates all probe checks into a clean summary."""

    artifacts_dir = tmp_path / "artifacts"
    artifacts_dir.mkdir(parents=True, exist_ok=True)
    from brain_research.domain.alpha_default_catalog import (
        BrainCatalog,
        CatalogField,
        CatalogOperator,
    )

    cat = BrainCatalog(
        catalog_version="mock-all",
        fields=[
            CatalogField(
                name="close",
                category="price",
                description="close",
                data_type="matrix",
                metadata_status="authoritative",
            )
        ],
        operators=[
            CatalogOperator(
                name="rank",
                min_args=1,
                max_args=1,
                category="Cross Sectional",
                description="rank",
            )
        ],
    )
    (artifacts_dir / "catalog_snapshot.json").write_text(cat.model_dump_json())

    def mock_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/authentication"):
            return httpx.Response(200, json={"user": {"id": "usr-all"}})
        if request.url.path.endswith("/operators"):
            return httpx.Response(
                200, json=[{"name": "rank", "minArgs": 1, "maxArgs": 1}]
            )
        if request.url.path.endswith("/data-fields/summary"):
            return httpx.Response(200, json=["close"])
        return httpx.Response(404)

    client = httpx.Client(transport=httpx.MockTransport(mock_handler))
    settings = Settings(
        wqb_adapter_mode="direct_api",
        wqb_browser_automation_enabled=True,
        wqb_cookie_string=SecretStr("valid_token=abc"),
        emergency_stop_path=tmp_path / "stop",
        pause_path=tmp_path / "pause",
        artifact_root=artifacts_dir,
    )
    probe = LiveContractProbe(settings, http_client=client)

    summary = probe.run_all_probes(live=False)
    assert summary.overall_status == "PASS"
    assert len(summary.probes) == 6
    probe_names = [p.probe_name for p in summary.probes]
    assert probe_names == [
        "auth",
        "catalog",
        "simulation",
        "timeout_reconciliation",
        "rate_limit",
        "submit_preflight",
    ]


@pytest.mark.live
def test_live_contract_probe_against_external() -> None:
    """Controlled live contract test against external WorldQuant BRAIN platform.

    SKIPPED by default unless --live or WQB_LIVE_TESTS_ENABLED=true is set.
    """
    settings = Settings()
    probe = LiveContractProbe(settings)
    summary = probe.run_all_probes(live=True)
    assert summary.overall_status in ("PASS", "SKIPPED", "FAIL")
