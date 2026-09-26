"""Unit tests for Portfolio Decorrelation AST Pre-filtering (Fast Pass) & Vectorized Detailed Pass."""

import time

import numpy as np
import pytest

from brain_research.application.portfolio import (
    PortfolioIntelligence,
    compute_ast_similarity,
)
from brain_research.domain.models import AlphaCandidate
from brain_research.domain.portfolio import PortfolioManager


@pytest.mark.unit
def test_standalone_compute_ast_similarity() -> None:
    """Test top-level compute_ast_similarity helper."""
    sim_identical = compute_ast_similarity("ts_rank(close, 10)", "ts_rank(close, 10)")
    assert sim_identical == 1.0

    sim_param_diff = compute_ast_similarity("ts_rank(close, 10)", "ts_rank(close, 20)")
    assert sim_param_diff == 1.0  # Constants abstracted to CONST

    sim_diff = compute_ast_similarity("ts_rank(close, 10)", "ts_stddev(volume, 50)")
    assert sim_diff < 0.50


@pytest.mark.unit
def test_fast_pass_ast_similarity_rejection() -> None:
    """Test Case 1: Identical / highly similar AST expressions are rejected by Fast Pass."""
    manager = PortfolioManager(max_ast_similarity=0.85)

    candidate = AlphaCandidate(
        candidate_id="cand_1",
        hypothesis_id="hyp_1",
        expression="ts_rank(close, 10)",
        fingerprint="fp1",
    )
    portfolio = ["ts_rank(close, 10)", "ts_stddev(open, 20)"]

    result = manager.check_decorrelation(candidate, portfolio)
    assert result.is_decorrelated is False
    assert result.fast_pass_rejected is True
    assert result.max_ast_similarity == 1.0
    assert "FAST_PASS_AST_SIMILARITY_EXCEEDS_THRESHOLD" in result.reason

    # Direct boolean check
    assert not manager.is_decorrelated(candidate, portfolio)


@pytest.mark.unit
def test_fast_pass_performance_boost_50_percent() -> None:
    """Test Case 2: Fast Pass reduces decorrelation check time by at least 50% on 100 Alphas."""
    manager = PortfolioManager(max_ast_similarity=0.85)
    np.random.seed(42)

    n_obs = 500
    candidate_expr = "ts_rank(close, 10)"
    cand_returns = list(np.random.randn(n_obs))

    candidate = AlphaCandidate(
        candidate_id="cand_perf",
        hypothesis_id="hyp_perf",
        expression=candidate_expr,
        fingerprint="fpperf",
    )

    # Build portfolio of 100 Alphas:
    # First item has high AST similarity (identical expression), rest are different
    portfolio_items: list[dict[str, object]] = []
    portfolio_returns_map: dict[str, list[float]] = {}

    portfolio_items.append(
        {
            "candidate_id": "port_alpha_0",
            "expression": "ts_rank(close, 10)",
        }
    )
    portfolio_returns_map["port_alpha_0"] = list(np.random.randn(n_obs))

    for i in range(1, 100):
        aid = f"port_alpha_{i}"
        expr = f"ts_stddev(open_{i}, 20) + volume_{i}"
        portfolio_items.append(
            {
                "candidate_id": aid,
                "expression": expr,
            }
        )
        portfolio_returns_map[aid] = list(np.random.randn(n_obs))

    # Warm-up / cache setup
    manager.cache_returns("cand_perf", cand_returns)
    for aid, rets in portfolio_returns_map.items():
        manager.cache_returns(aid, rets)

    # Measure A: Full Detailed Pass (compute time-series correlation for all 100 alphas without Fast Pass)
    cand_arr = np.asarray(cand_returns)
    t0 = time.perf_counter()
    for _ in range(5):
        for aid, rets in portfolio_returns_map.items():
            manager.compute_vectorized_pearson(cand_arr, rets)
    t_full = (time.perf_counter() - t0) / 5

    # Measure B: Fast Pass (short-circuits instantly on AST similarity of item 0)
    t0 = time.perf_counter()
    for _ in range(5):
        res = manager.check_decorrelation(
            candidate,
            portfolio_items,
            candidate_returns=cand_returns,
            existing_returns_map=portfolio_returns_map,
        )
        assert res.fast_pass_rejected is True
    t_fast = (time.perf_counter() - t0) / 5

    # Verify time reduction >= 50%
    assert t_fast <= t_full * 0.50, (
        f"Fast pass time {t_fast:.6f}s not <= 50% of full time {t_full:.6f}s"
    )


@pytest.mark.unit
def test_detailed_pass_catches_true_violations_without_missing_any() -> None:
    """Test Case 3: Ensure true correlation violations are caught in Detailed Pass, not missed."""
    manager = PortfolioManager(max_ast_similarity=0.85, max_correlation_threshold=0.70)
    np.random.seed(123)

    n_obs = 100
    base_returns = np.random.randn(n_obs)

    # Candidate with distinct AST structure (passes Fast Pass)
    candidate_expr = "ts_mean(close, 5)"
    cand_returns = list(base_returns + 0.05 * np.random.randn(n_obs))

    candidate = AlphaCandidate(
        candidate_id="cand_test3",
        hypothesis_id="hyp_test3",
        expression=candidate_expr,
        fingerprint="fp3",
    )

    # Portfolio alpha with different AST structure but 95% return correlation (> 0.70)
    port_expr = "volume / (ts_stddev(price, 30) + 1.0)"
    port_returns = list(base_returns + 0.05 * np.random.randn(n_obs))

    portfolio = [
        {
            "candidate_id": "port_alpha_corr",
            "expression": port_expr,
        }
    ]
    returns_map = {"port_alpha_corr": port_returns}

    result = manager.check_decorrelation(
        candidate,
        portfolio,
        candidate_returns=cand_returns,
        existing_returns_map=returns_map,
    )

    # Must fail decorrelation check due to high correlation in Detailed Pass
    assert result.is_decorrelated is False
    assert result.fast_pass_rejected is False  # Passed AST check
    assert result.max_correlation is not None
    assert result.max_correlation > 0.70
    assert "DETAILED_CORRELATION_EXCEEDS_THRESHOLD" in result.reason

    # Sub-test 3b: Truly decorrelated candidate (low AST similarity AND low correlation)
    uncorrelated_returns = list(np.random.randn(n_obs))
    result_decorr = manager.check_decorrelation(
        candidate,
        portfolio,
        candidate_returns=uncorrelated_returns,
        existing_returns_map=returns_map,
    )
    assert result_decorr.is_decorrelated is True
    assert result_decorr.fast_pass_rejected is False
    assert result_decorr.max_correlation is not None
    assert result_decorr.max_correlation <= 0.70


@pytest.mark.unit
def test_portfolio_intelligence_service_integration() -> None:
    """Test PortfolioIntelligence service integration with PortfolioManager."""
    intel = PortfolioIntelligence()

    cand = AlphaCandidate(
        candidate_id="cand_intel",
        hypothesis_id="hyp_intel",
        expression="ts_rank(close, 10)",
        fingerprint="fpintel",
    )

    # Fast pass rejection
    is_decorr = intel.is_decorrelated(cand, ["ts_rank(close, 10)"])
    assert is_decorr is False

    # Check decorrelation result details
    det = intel.check_decorrelation(cand, ["ts_rank(close, 10)"])
    assert det.fast_pass_rejected is True

    # Vector returns caching
    arr = intel.cache_returns(
        "cand_intel", [1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 8.0, 9.0, 10.0]
    )
    assert isinstance(arr, np.ndarray)
    assert len(arr) == 10
