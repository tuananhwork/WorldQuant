"""TDD Unit Tests for ADR-199:
Pearson Linear Correlation Alignment & Gated Self-Correlation Check for IS-Passed Alphas.
"""

from unittest.mock import MagicMock

from brain_research.domain.models import AlphaCandidate
from brain_research.domain.models_core import ExecutionMode, ExternalOperationStatus
from brain_research.domain.models_execution import SimulationResult
from brain_research.domain.portfolio_correlation import compute_pnl_correlation
from brain_research.graph.nodes.evaluation_nodes import _evaluate


def test_compute_pnl_correlation_defaults_to_pearson() -> None:
    """Verify compute_pnl_correlation defaults to Pearson linear correlation."""
    x = [1.0, 2.0, 3.0, 4.0, 10.0]
    y = [1.0, 2.0, 3.0, 4.0, 12.0]

    # In Pearson, this linear surge gives very high correlation ~0.99
    r_default = compute_pnl_correlation(x, y)
    r_pearson = compute_pnl_correlation(x, y, method="pearson")

    assert round(r_default, 4) == round(r_pearson, 4), (
        f"Expected default to match pearson, got {r_default} vs {r_pearson}"
    )
    # Pearson and Spearman are both 1.0 on perfectly ranked data, but let's test non-linear rank preservation
    x2 = [1.0, 2.0, 3.0, 10.0]
    y2 = [1.0, 2.0, 3.0, 4.0]
    # Spearman rank is 1.0 because orders are identical [0, 1, 2, 3]
    # Pearson will be less than 1.0 because x2 has non-linear surge
    p_corr = compute_pnl_correlation(x2, y2, method="pearson")
    s_corr = compute_pnl_correlation(x2, y2, method="spearman")
    assert round(s_corr, 4) == 1.0
    assert round(p_corr, 4) < 0.95
    assert round(compute_pnl_correlation(x2, y2), 4) == round(p_corr, 4)


def test_gated_self_correlation_only_checks_is_passed_candidates() -> None:
    """Verify that _evaluate ONLY triggers self-correlation check for candidates
    that PASSED In-Sample criteria, and ignores failed candidates to avoid API latency and rate limits.
    """
    mock_browser = MagicMock()
    mock_browser.fetch_alpha_check.return_value = {
        "SELF_CORRELATION": {
            "name": "SELF_CORRELATION",
            "result": "FAIL",
            "value": 0.923,
        }
    }

    # Candidate 1: Passed IS (Sharpe 1.80, Fitness 1.10)
    cand_pass = AlphaCandidate(
        candidate_id="cand-pass",
        expression="group_neutralize(ts_decay_linear(rank(close), 5), subindustry)",
        fingerprint="fp-pass",
    )
    sim_pass = SimulationResult(
        operation_key="op-pass",
        candidate_id=cand_pass.candidate_id,
        alpha_id="alpha-pass-1",
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.REAL,
        metrics={
            "sharpe": 1.80,
            "fitness": 1.10,
            "turnover": 0.35,
            "pnl": 5000000.0,
            "returns": 0.12,
        },
        checks=[
            {"name": "LOW_SHARPE", "result": "PASS"},
            {"name": "LOW_FITNESS", "result": "PASS"},
            {"name": "SELF_CORRELATION", "result": "PENDING"},
        ],
    )

    # Candidate 2: Failed IS (Sharpe 0.50, Fitness 0.20)
    cand_fail = AlphaCandidate(
        candidate_id="cand-fail",
        expression="group_neutralize(ts_decay_linear(rank(volume), 5), subindustry)",
        fingerprint="fp-fail",
    )
    sim_fail = SimulationResult(
        operation_key="op-fail",
        candidate_id=cand_fail.candidate_id,
        alpha_id="alpha-fail-2",
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.REAL,
        metrics={
            "sharpe": 0.50,
            "fitness": 0.20,
            "turnover": 0.40,
            "pnl": 100000.0,
            "returns": 0.02,
        },
        checks=[
            {"name": "LOW_SHARPE", "result": "FAIL"},
            {"name": "LOW_FITNESS", "result": "FAIL"},
            {"name": "SELF_CORRELATION", "result": "PENDING"},
        ],
    )

    state = {
        "run_id": "run-self-corr",
        "iteration_id": "iteration-1",
        "candidate": cand_pass.model_dump(mode="json"),
        "simulation": sim_pass.model_dump(mode="json"),
        "candidate_batch": [
            cand_pass.model_dump(mode="json"),
            cand_fail.model_dump(mode="json"),
        ],
        "simulation_batch": [
            sim_pass.model_dump(mode="json"),
            sim_fail.model_dump(mode="json"),
        ],
        "evaluation_policy": {"version": "p1", "min_sharpe": 1.25, "min_fitness": 1.0},
    }

    result = _evaluate(state, browser=mock_browser)

    # 1. fetch_alpha_check should be called for cand_pass but NEVER for cand_fail
    assert mock_browser.fetch_alpha_check.call_count == 1
    mock_browser.fetch_alpha_check.assert_called_with("alpha-pass-1")

    # 2. Because SELF_CORRELATION returned FAIL (0.923), cand_pass should now be rejected for self-correlation
    assert result["evaluation"]["passed"] is False
    assert any(
        "SELF_CORRELATION" in str(r) for r in result["evaluation"]["rejection_reasons"]
    )
    assert (
        result.get("self_correlation") == 0.923
        or result["evaluation"]["scorecard"].get("self_correlation") == 0.923
    )
