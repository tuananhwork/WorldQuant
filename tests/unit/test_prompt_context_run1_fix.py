"""Unit tests for Run 1 prompt context fix and direct API submit auth renewal."""

from pathlib import Path

import httpx
from pydantic import SecretStr

from brain_research.adapters.direct_api import BrainDirectApiAdapter
from brain_research.config import Settings
from brain_research.domain.evaluation import EvaluationPolicy
from brain_research.domain.models import (
    SubmissionRequest,
    SubmissionStatus,
)
from brain_research.graph.nodes.evaluation_nodes import (
    build_evaluation_reflection_feedback,
)


def test_build_evaluation_reflection_feedback_dynamic_policy_and_no_hardcoding() -> None:
    """Ensure build_evaluation_reflection_feedback reads thresholds dynamically and omits operator names."""
    metrics = {"sharpe": 1.10, "turnover": 0.30, "fitness": 0.80, "pnl": 250000.0}
    policy = EvaluationPolicy(version="test-v1", min_sharpe=1.50, min_fitness=1.00, max_turnover=0.40)

    # 1. Test low sharpe / low fitness with custom policy
    feedback = build_evaluation_reflection_feedback(
        candidate_expr="rank(close)",
        metrics=metrics,
        rejection_reasons=["LOW_SHARPE", "LOW_FITNESS"],
        policy=policy,
    )

    assert "Sharpe=1.10" in feedback
    assert "policy hurdle: 1.50" in feedback
    assert "deficit: 0.40" in feedback
    assert "Fitness=0.80" in feedback
    assert "policy hurdle: 1.00" in feedback
    assert "deficit: 0.20" in feedback
    assert "group_neutralize" not in feedback
    assert "ts_decay_linear" not in feedback

    # 2. Test high turnover with custom policy max_turnover
    metrics_to = {"sharpe": 1.60, "turnover": 0.55, "fitness": 1.20}
    feedback_to = build_evaluation_reflection_feedback(
        candidate_expr="rank(close)",
        metrics=metrics_to,
        rejection_reasons=["HIGH_TURNOVER"],
        policy=policy,
    )

    assert "turnover=0.5500" in feedback_to
    assert "policy max: 0.4000" in feedback_to
    assert "excess: +0.1500" in feedback_to
    assert "group_neutralize" not in feedback_to
    assert "ts_decay_linear" not in feedback_to

    # 3. Test concentration feedback
    feedback_con = build_evaluation_reflection_feedback(
        candidate_expr="rank(close)",
        metrics={"pnl": 100000.0},
        rejection_reasons=["CONCENTRATED_WEIGHT"],
        policy=policy,
    )

    assert "CONCENTRATED_WEIGHT" in feedback_con
    assert "Observed PnL: $100,000" in feedback_con
    assert "group_neutralize" not in feedback_con
    assert "TOP3000" not in feedback_con


def test_submit_step2_http403_auth_renewal_success(tmp_path: Path) -> None:
    """Ensure Step 2 HTTP 403 (without selfCorrelated) raises BrowserAuthenticationRequiredError

    and triggers auth cookie renewal & successful submission retry.
    """
    submit_calls: list[str] = []
    cookies_seen: list[str] = []

    def mock_handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if request.method == "POST" and path == "/alphas/alpha-403-test/submit":
            submit_calls.append(path)
            cookie = request.headers.get("Cookie", "")
            cookies_seen.append(cookie)

            if len(submit_calls) == 1:
                # Step 1: Passes initial submit check
                return httpx.Response(200, json={"status": "CHECKING", "stage": "IS"})
            elif len(submit_calls) == 2 and "expired_cookie" in cookie:
                # Step 2: Session expired (HTTP 403 without selfCorrelated)
                return httpx.Response(403, json={"message": "Forbidden", "is": False, "result": "Access Denied"})
            elif "renewed_cookie" in cookie:
                # Step 2 retry: After cookie renewal
                return httpx.Response(200, json={"status": "SUBMITTED", "stage": "OS"})

        if request.method == "POST" and path.endswith("/authentication"):
            return httpx.Response(
                201,
                json={"id": "user-403"},
                headers={"Set-Cookie": "t=renewed_cookie; Path=/"},
            )

        if request.method == "GET" and path == "/alphas/alpha-403-test":
            return httpx.Response(
                200,
                json={
                    "id": "alpha-403-test",
                    "status": "ACTIVE",
                    "stage": "OS",
                    "dateSubmitted": "2026-09-16T12:00:00Z",
                    "is": {"sharpe": 2.2, "fitness": 1.6, "turnover": 0.20, "returns": 0.15},
                },
            )
        return httpx.Response(404)

    client = httpx.Client(transport=httpx.MockTransport(mock_handler))
    settings = Settings(
        wqb_adapter_mode="direct_api",
        wqb_browser_automation_enabled=True,
        wqb_email=SecretStr("test@worldquant.com"),
        wqb_password=SecretStr("pass403"),
        wqb_cookie_string=SecretStr("t=expired_cookie"),
        wqb_check_submission_before_submit=False,
        emergency_stop_path=tmp_path / "stop",
        pause_path=tmp_path / "pause",
        artifact_root=tmp_path / "artifacts",
    )

    adapter = BrainDirectApiAdapter(
        settings,
        http_client=client,
        submit_delay_seconds=0.0,
    )

    req = SubmissionRequest(
        operation_key="op-403-renewal",
        candidate_id="cand-403-1",
        candidate_fingerprint="fp-403-1",
        policy_version="v1.0",
        evidence_refs=["ref-1"],
        alpha_id="alpha-403-test",
        expression="rank(close)",
    )

    rec = adapter.submit(req)

    assert rec.status == SubmissionStatus.SUCCEEDED
    assert rec.alpha_id == "alpha-403-test"
    assert rec.stage == "OS"
    assert len(submit_calls) == 3  # Step 1, Step 2 (403), Step 2 (renewed)
    assert "expired_cookie" in cookies_seen[1]
    assert "renewed_cookie" in cookies_seen[2]


def test_submit_step2_http403_self_correlated_business_rejection(tmp_path: Path) -> None:
    """Ensure Step 2 HTTP 403 WITH selfCorrelated in body is treated as business rejection."""
    submit_calls: list[str] = []

    def mock_handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if request.method == "POST" and path == "/alphas/alpha-selfcorr-test/submit":
            submit_calls.append(path)
            if len(submit_calls) == 1:
                return httpx.Response(200, json={"status": "CHECKING", "stage": "IS"})
            else:
                # Step 2: HTTP 403 with selfCorrelated payload
                return httpx.Response(
                    403,
                    json={
                        "is": {"checks": [{"name": "SELF_CORRELATION", "result": "FAIL", "value": 0.85}]},
                        "selfCorrelated": True,
                        "message": "Alpha is self-correlated with existing submission",
                    },
                )

        if request.method == "GET" and path == "/alphas/alpha-selfcorr-test":
            return httpx.Response(
                200,
                json={"id": "alpha-selfcorr-test", "status": "REJECTED", "stage": "IS"},
            )
        return httpx.Response(404)

    client = httpx.Client(transport=httpx.MockTransport(mock_handler))
    settings = Settings(
        wqb_adapter_mode="direct_api",
        wqb_browser_automation_enabled=True,
        wqb_email=SecretStr("test@worldquant.com"),
        wqb_password=SecretStr("pass403"),
        wqb_cookie_string=SecretStr("t=valid_cookie"),
        wqb_check_submission_before_submit=False,
        emergency_stop_path=tmp_path / "stop",
        pause_path=tmp_path / "pause",
        artifact_root=tmp_path / "artifacts",
    )

    adapter = BrainDirectApiAdapter(
        settings,
        http_client=client,
        submit_delay_seconds=0.0,
    )

    req = SubmissionRequest(
        operation_key="op-selfcorr-rejection",
        candidate_id="cand-selfcorr-1",
        candidate_fingerprint="fp-selfcorr-1",
        policy_version="v1.0",
        evidence_refs=["ref-1"],
        alpha_id="alpha-selfcorr-test",
        expression="rank(close)",
    )

    rec = adapter.submit(req)

    assert rec.status == SubmissionStatus.FAILED
    assert len(submit_calls) == 2
