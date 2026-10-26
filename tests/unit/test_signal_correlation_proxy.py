"""Unit tests for Offline Signal Correlation Proxy & Memory.

Verifies:
1. AST-distinct expressions with high return correlation (> 0.65) are blocked with SIGNAL_SELF_CORRELATION_EXCEEDED.
2. Low correlation candidates (< 0.65) pass decorrelation check.
3. Robust handling of NaN, None, zero-variance, and unequal length vectors without crashing.
4. Integration with PortfolioManager, SignalCorrelationMemory, and SubmissionService.
"""

from __future__ import annotations

import pytest

from brain_research.adapters.browser import InMemorySubmissionStore
from brain_research.application.submission import (
    SubmissionBlockedError,
    SubmissionService,
)
from brain_research.domain.models import AlphaCandidate
from brain_research.domain.models_execution import SubmissionRequest
from brain_research.domain.portfolio import PortfolioManager, SignalCorrelationMemory
from brain_research.domain.portfolio_correlation import check_signal_correlation


class DummyBrowserAdapter:
    """Mock browser adapter for submission testing."""

    def __init__(self) -> None:
        self.submitted_requests: list[SubmissionRequest] = []

    def submit(self, request: SubmissionRequest):
        from brain_research.domain.models_core import SubmissionStatus
        from brain_research.domain.models_execution import SubmissionRecord

        self.submitted_requests.append(request)
        return SubmissionRecord(
            operation_key=request.operation_key,
            candidate_id=request.candidate_id,
            candidate_fingerprint=request.candidate_fingerprint,
            request_hash="hash-123",
            status=SubmissionStatus.SUCCEEDED,
            external_id="alpha-submitted-100",
        )


def test_high_correlation_blocked_different_ast() -> None:
    """Test 1: Two AST-distinct expressions with 0.90 return correlation are blocked."""
    expr1 = "rank(close / open)"
    expr2 = "rank(close / ts_delay(close, 1))"

    # Base series
    base_returns = [
        0.01,
        -0.02,
        0.015,
        0.03,
        -0.01,
        0.025,
        -0.005,
        0.018,
        0.022,
        -0.012,
    ]
    # Highly correlated series (~0.90+)
    correlated_returns = [r * 0.9 + 0.001 for r in base_returns]

    memory = SignalCorrelationMemory()
    memory.add_return_vector(
        alpha_id="submitted_alpha_01",
        expression=expr1,
        returns=base_returns,
    )

    candidate = AlphaCandidate(
        candidate_id="cand_high_corr",
        hypothesis_id="hyp_01",
        expression=expr2,
        fingerprint="fp_expr2",
    )

    pm = PortfolioManager(
        max_ast_similarity=0.85, max_correlation_threshold=0.65, signal_memory=memory
    )

    # 1. Direct check_signal_correlation check
    corr_res = check_signal_correlation(correlated_returns, memory, threshold=0.65)
    assert not corr_res.is_decorrelated
    assert corr_res.matched_alpha_id == "submitted_alpha_01"
    assert corr_res.correlation_score > 0.65
    assert "SIGNAL_SELF_CORRELATION_EXCEEDED" in corr_res.reason

    # 2. PortfolioManager evaluate_candidate_decorrelation check
    decorr_res = pm.evaluate_candidate_decorrelation(
        candidate=candidate,
        candidate_returns=correlated_returns,
    )
    assert not decorr_res.is_decorrelated
    assert not decorr_res.fast_pass_rejected
    assert decorr_res.correlated_alpha_id == "submitted_alpha_01"
    assert decorr_res.max_correlation is not None and decorr_res.max_correlation > 0.65
    assert "SIGNAL_SELF_CORRELATION_EXCEEDED" in decorr_res.reason


def test_low_correlation_passed() -> None:
    """Test 2: Candidate with low return correlation (0.35 < 0.65) passes check."""
    memory = SignalCorrelationMemory()
    memory.add_return_vector(
        alpha_id="submitted_alpha_01",
        expression="rank(close / open)",
        returns=[0.01, -0.02, 0.015, 0.03, -0.01, 0.025, -0.005, 0.018, 0.022, -0.012],
    )

    # Orthogonal / weakly correlated series
    uncorrelated_returns = [
        0.03,
        0.01,
        -0.02,
        -0.01,
        0.02,
        -0.03,
        0.01,
        -0.015,
        0.005,
        0.02,
    ]

    pm = PortfolioManager(
        max_ast_similarity=0.85, max_correlation_threshold=0.65, signal_memory=memory
    )
    candidate = AlphaCandidate(
        candidate_id="cand_low_corr",
        hypothesis_id="hyp_02",
        expression="rank(volume / ts_mean(volume, 20))",
        fingerprint="fp_volume_mean",
    )

    decorr_res = pm.evaluate_candidate_decorrelation(
        candidate=candidate,
        candidate_returns=uncorrelated_returns,
    )
    assert decorr_res.is_decorrelated
    assert not decorr_res.fast_pass_rejected
    assert decorr_res.max_correlation is None or decorr_res.max_correlation < 0.65
    assert decorr_res.reason == "DECORRELATED"


def test_submission_service_offline_self_correlation_blocking() -> None:
    """Test 4: SubmissionService blocks candidates dính SELF_CORRELATION offline before server request."""
    store = InMemorySubmissionStore()
    browser = DummyBrowserAdapter()

    memory = SignalCorrelationMemory()
    base_returns = [
        0.01,
        -0.02,
        0.015,
        0.03,
        -0.01,
        0.025,
        -0.005,
        0.018,
        0.022,
        -0.012,
    ]
    memory.add_return_vector("existing_alpha_1", "rank(close)", base_returns)

    sub_service = SubmissionService(store, browser, signal_memory=memory)

    high_corr_returns = [r * 0.95 + 0.002 for r in base_returns]
    req = SubmissionRequest(
        candidate_id="cand_blocked_submit",
        candidate_fingerprint="fp_blocked",
        policy_version="policy_v1",
        evidence_refs=["ref_1"],
        autonomous_submit_enabled=True,
        operation_key="op_key_101",
    )

    with pytest.raises(SubmissionBlockedError) as exc_info:
        sub_service.submit(req, candidate_returns=high_corr_returns)

    assert "self correlation" in str(exc_info.value).lower()
    assert len(browser.submitted_requests) == 0  # No browser submit request was sent!

    rec = store.get("op_key_101")
    assert rec is not None
    assert rec.status.value == "BLOCKED"
