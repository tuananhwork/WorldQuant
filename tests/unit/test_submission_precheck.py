"""Unit tests for Submission Pre-Check mechanism via GET /alphas/{id}/check before submitting."""

from __future__ import annotations

from pathlib import Path

import httpx
from pydantic import SecretStr

from brain_research.adapters.direct_api import BrainDirectApiAdapter
from brain_research.config import Settings
from brain_research.domain.memory import ResearchMemory
from brain_research.domain.models_core import SubmissionStatus
from brain_research.domain.models_execution import SubmissionRequest


def _make_adapter(
    tmp_path: Path,
    mock_handler=None,
    submit_delay_seconds: float = 0.0,
    memory: ResearchMemory | None = None,
) -> BrainDirectApiAdapter:
    settings = Settings(
        wqb_adapter_mode="direct_api",
        wqb_browser_automation_enabled=True,
        wqb_email=SecretStr("user@worldquant.com"),
        wqb_password=SecretStr("pass123"),
        wqb_cookie_string=SecretStr("t=valid_token"),
        emergency_stop_path=tmp_path / "stop",
        pause_path=tmp_path / "pause",
        artifact_root=tmp_path / "artifacts",
    )
    client = (
        httpx.Client(transport=httpx.MockTransport(mock_handler))
        if mock_handler
        else None
    )
    return BrainDirectApiAdapter(
        settings,
        http_client=client,
        submit_delay_seconds=submit_delay_seconds,
        research_memory=memory or ResearchMemory(),
    )


def test_check_submission_success(tmp_path: Path) -> None:
    """Verify check_submission queries GET /alphas/{id}/check and returns data."""

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "GET"
        assert request.url.path == "/alphas/alpha-pass-1/check"
        return httpx.Response(
            200,
            json={
                "is": {
                    "checks": [
                        {
                            "name": "LOW_SHARPE",
                            "result": "PASS",
                            "limit": 1.25,
                            "value": 2.18,
                        },
                        {
                            "name": "LOW_FITNESS",
                            "result": "PASS",
                            "limit": 1.0,
                            "value": 1.59,
                        },
                        {
                            "name": "LOW_TURNOVER",
                            "result": "PASS",
                            "limit": 0.01,
                            "value": 0.24,
                        },
                        {
                            "name": "HIGH_TURNOVER",
                            "result": "PASS",
                            "limit": 0.7,
                            "value": 0.24,
                        },
                        {"name": "CONCENTRATED_WEIGHT", "result": "PASS"},
                        {
                            "name": "LOW_SUB_UNIVERSE_SHARPE",
                            "result": "PASS",
                            "limit": 0.94,
                            "value": 1.6,
                        },
                        {
                            "name": "SELF_CORRELATION",
                            "result": "PASS",
                            "limit": 0.7,
                            "value": 0.45,
                        },
                        {"name": "MATCHES_COMPETITION", "result": "PASS"},
                    ]
                }
            },
        )

    adapter = _make_adapter(tmp_path, mock_handler=handler)
    res = adapter.check_submission("alpha-pass-1")
    assert isinstance(res, dict)
    checks = res.get("is", {}).get("checks", [])
    assert len(checks) == 8
    assert all(c["result"] == "PASS" for c in checks)


def test_check_submission_polls_pending_to_pass(tmp_path: Path) -> None:
    """Verify check_submission polls while check is PENDING until PASS."""
    call_count = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal call_count
        call_count += 1
        sc_res = "PENDING" if call_count < 3 else "PASS"
        return httpx.Response(
            200,
            json={
                "is": {
                    "checks": [
                        {"name": "LOW_SHARPE", "result": "PASS", "value": 2.0},
                        {
                            "name": "SELF_CORRELATION",
                            "result": sc_res,
                            "value": 0.5 if sc_res == "PASS" else None,
                        },
                    ]
                }
            },
        )

    adapter = _make_adapter(tmp_path, mock_handler=handler, submit_delay_seconds=5.0)
    res = adapter.check_submission(
        "alpha-poll-1", poll_pending=True, poll_interval=0.01
    )
    assert call_count == 3
    checks = res.get("is", {}).get("checks", [])
    sc = next(c for c in checks if c["name"] == "SELF_CORRELATION")
    assert sc["result"] == "PASS"


def test_submit_blocks_and_avoids_submit_post_when_check_fails(tmp_path: Path) -> None:
    """When GET /check indicates SELF_CORRELATION: FAIL, POST /submit must NOT be called."""
    submit_calls: list[str] = []
    check_calls: list[str] = []
    memory = ResearchMemory()

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/alphas/alpha-fail-corr/check":
            check_calls.append(path)
            return httpx.Response(
                200,
                json={
                    "is": {
                        "checks": [
                            {
                                "name": "LOW_SHARPE",
                                "result": "PASS",
                                "limit": 1.25,
                                "value": 2.18,
                            },
                            {
                                "name": "LOW_FITNESS",
                                "result": "PASS",
                                "limit": 1.0,
                                "value": 1.59,
                            },
                            {
                                "name": "SELF_CORRELATION",
                                "result": "FAIL",
                                "limit": 0.7,
                                "value": 0.8767,
                            },
                        ],
                        "selfCorrelated": {
                            "records": [
                                [
                                    "gJjVXQo0",
                                    None,
                                    "EQUITY",
                                    "USA",
                                    "TOP3000",
                                    0.8767,
                                    2.16,
                                    0.12,
                                    0.15,
                                    1.95,
                                    0.0016,
                                ],
                                [
                                    "Wj723qRZ",
                                    None,
                                    "EQUITY",
                                    "USA",
                                    "TOP3000",
                                    0.8089,
                                    1.51,
                                    0.10,
                                    0.15,
                                    1.26,
                                    0.0014,
                                ],
                            ]
                        },
                    }
                },
            )
        if path == "/alphas/alpha-fail-corr/submit":
            submit_calls.append(path)
            return httpx.Response(403, json={"error": "forbidden"})
        if path == "/alphas/alpha-fail-corr":
            return httpx.Response(
                200,
                json={"id": "alpha-fail-corr", "stage": "IS", "status": "UNSUBMITTED"},
            )
        return httpx.Response(404)

    adapter = _make_adapter(tmp_path, mock_handler=handler, memory=memory)
    req = SubmissionRequest(
        operation_key="op-sub-fail-corr",
        candidate_id="cand-corr-1",
        candidate_fingerprint="fp-corr-1",
        policy_version="v1.0",
        evidence_refs=["ref-1"],
        alpha_id="alpha-fail-corr",
        expression="rank(close / cap)",
    )
    rec = adapter.submit(req)

    # 1. Check endpoint was called
    assert len(check_calls) == 1
    # 2. Critical: POST /submit was NEVER called!
    assert len(submit_calls) == 0, "POST /submit should NOT be called when check fails!"
    # 3. Status is FAILED
    assert rec.status == SubmissionStatus.FAILED
    assert any("CHECK_FAIL:SELF_CORRELATION" in ref for ref in rec.evidence_refs)
    # 4. Correlation feedback was ingested into memory
    assert len(memory.known_correlations) >= 1
    corr_ids = [c["correlated_alpha_id"] for c in memory.known_correlations]
    assert "gJjVXQo0" in corr_ids
    assert "Wj723qRZ" in corr_ids
    assert any(c["max_correlation"] == 0.8767 for c in memory.known_correlations)
    assert adapter.last_correlation_feedback is not None
    assert "cap" in adapter.last_correlation_feedback.detected_toxic_denominators


def test_submit_blocks_when_other_checks_fail(tmp_path: Path) -> None:
    """When GET /check has LOW_SUB_UNIVERSE_SHARPE: FAIL, POST /submit must NOT be called."""
    submit_calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/alphas/alpha-subuniv-fail/check":
            return httpx.Response(
                200,
                json={
                    "is": {
                        "checks": [
                            {"name": "LOW_SHARPE", "result": "PASS", "value": 2.1},
                            {
                                "name": "LOW_SUB_UNIVERSE_SHARPE",
                                "result": "FAIL",
                                "limit": 0.94,
                                "value": 0.65,
                            },
                            {
                                "name": "SELF_CORRELATION",
                                "result": "PASS",
                                "value": 0.3,
                            },
                        ]
                    }
                },
            )
        if path == "/alphas/alpha-subuniv-fail/submit":
            submit_calls.append(path)
            return httpx.Response(200, json={})
        if path == "/alphas/alpha-subuniv-fail":
            return httpx.Response(
                200,
                json={
                    "id": "alpha-subuniv-fail",
                    "stage": "IS",
                    "status": "UNSUBMITTED",
                },
            )
        return httpx.Response(404)

    adapter = _make_adapter(tmp_path, mock_handler=handler)
    req = SubmissionRequest(
        operation_key="op-sub-subuniv-fail",
        candidate_id="cand-subuniv-1",
        candidate_fingerprint="fp-subuniv-1",
        policy_version="v1.0",
        evidence_refs=["ref-1"],
        alpha_id="alpha-subuniv-fail",
        expression="close",
    )
    rec = adapter.submit(req)
    assert len(submit_calls) == 0
    assert rec.status == SubmissionStatus.FAILED
    assert any("CHECK_FAIL:LOW_SUB_UNIVERSE_SHARPE" in ref for ref in rec.evidence_refs)


def test_submit_proceeds_to_submit_when_check_passes(tmp_path: Path) -> None:
    """When GET /check has all PASS (or WARNING), POST /submit is executed and reconciles OS."""
    submit_calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/alphas/alpha-all-pass/check":
            return httpx.Response(
                200,
                json={
                    "is": {
                        "checks": [
                            {"name": "LOW_SHARPE", "result": "PASS", "value": 2.1},
                            {"name": "LOW_FITNESS", "result": "PASS", "value": 1.5},
                            {"name": "LOW_TURNOVER", "result": "PASS", "value": 0.2},
                            {"name": "HIGH_TURNOVER", "result": "PASS", "value": 0.2},
                            {"name": "CONCENTRATED_WEIGHT", "result": "PASS"},
                            {
                                "name": "LOW_SUB_UNIVERSE_SHARPE",
                                "result": "PASS",
                                "value": 1.5,
                            },
                            {
                                "name": "SELF_CORRELATION",
                                "result": "PASS",
                                "value": 0.25,
                            },
                            {
                                "name": "UNITS",
                                "result": "WARNING",
                                "message": "Incompatible unit warning",
                            },
                            {"name": "MATCHES_COMPETITION", "result": "PASS"},
                        ]
                    }
                },
            )
        if path == "/alphas/alpha-all-pass/submit":
            submit_calls.append(path)
            return httpx.Response(201, json={"status": "SUBMITTED", "stage": "OS"})
        if path == "/alphas/alpha-all-pass":
            return httpx.Response(
                200,
                json={
                    "id": "alpha-all-pass",
                    "status": "ACTIVE",
                    "stage": "OS",
                    "dateSubmitted": "2026-09-08T10:00:00Z",
                    "is": {
                        "sharpe": 2.1,
                        "fitness": 1.5,
                        "turnover": 0.2,
                        "returns": 0.15,
                    },
                },
            )
        return httpx.Response(404)

    adapter = _make_adapter(tmp_path, mock_handler=handler)
    req = SubmissionRequest(
        operation_key="op-sub-all-pass",
        candidate_id="cand-pass-1",
        candidate_fingerprint="fp-pass-1",
        policy_version="v1.0",
        evidence_refs=["ref-1"],
        alpha_id="alpha-all-pass",
        expression="close",
    )
    rec = adapter.submit(req)
    assert len(submit_calls) >= 1
    assert rec.status == SubmissionStatus.SUCCEEDED
    assert rec.stage == "OS"
    assert rec.date_submitted == "2026-09-08T10:00:00Z"
