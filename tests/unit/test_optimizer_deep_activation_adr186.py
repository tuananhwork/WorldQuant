"""Unit tests for ADR-186: Activate Deep Alpha Optimization For IS-Passed Candidates.

Verifies:
1. When inherited initial_variants do not improve the baseline at Step 1,
   the optimizer does NOT early-stop immediately.
2. The optimizer proceeds to Step 2 and generates fresh optimization variants.
"""

from unittest.mock import MagicMock

from brain_research.application.optimizer import AlphaOptimizerEngine
from brain_research.domain.alpha import default_catalog
from brain_research.domain.models import AlphaCandidate, CandidateEvaluation
from brain_research.domain.models_core import ExecutionMode, ExternalOperationStatus
from brain_research.domain.models_execution import SimulationResult


def test_optimizer_does_not_early_stop_when_initial_variants_unimproved():
    """Optimizer must not terminate at Step 1 when inherited variants fail to beat the champion."""
    catalog = default_catalog()
    mock_modeler = MagicMock()
    mock_modeler.refine_candidate_with_llm.return_value = [
        AlphaCandidate(
            candidate_id="cand-s2-v1",
            expression="group_neutralize(ts_decay_linear(rank(close), 15), subindustry)",
            fingerprint="fp-s2v1",
            status="STATIC_VALID",
        )
    ]

    engine = AlphaOptimizerEngine(
        catalog=catalog,
        max_steps=2,
        modeler=mock_modeler,
    )

    champion_cand = AlphaCandidate(
        candidate_id="cand-champ",
        expression="group_neutralize(ts_decay_linear(rank(close), 10), subindustry)",
        fingerprint="fp-champ",
        status="STATIC_VALID",
    )
    initial_eval = CandidateEvaluation(
        candidate_id="cand-champ",
        policy_version="eval-v1",
        passed=True,
        scorecard={"sharpe": 1.76, "fitness": 1.04},
        rejection_reasons=[],
    )
    initial_sim = SimulationResult(
        operation_key="op-champ",
        candidate_id="cand-champ",
        execution_mode=ExecutionMode.SIMULATED,
        status=ExternalOperationStatus.SUCCEEDED,
        metrics={"sharpe": 1.76, "fitness": 1.04, "turnover": 0.25, "pnl": 50000.0},
    )

    # Initial inherited variant that has a LOWER score than the champion
    inferior_variant = AlphaCandidate(
        candidate_id="cand-inferior",
        expression="rank(close)",
        fingerprint="fp-inferior",
        status="STATIC_VALID",
    )

    mock_browser = MagicMock()
    # When inferior variant is simulated in Step 1, return lower Sharpe
    sim_inferior = SimulationResult(
        operation_key="op-inf",
        candidate_id="cand-inferior",
        execution_mode=ExecutionMode.SIMULATED,
        status=ExternalOperationStatus.SUCCEEDED,
        metrics={"sharpe": 1.00, "fitness": 0.50, "turnover": 0.35, "pnl": 10000.0},
    )
    # When fresh variant is simulated in Step 2, return higher Sharpe
    sim_improved = SimulationResult(
        operation_key="op-s2",
        candidate_id="cand-s2-v1",
        execution_mode=ExecutionMode.SIMULATED,
        status=ExternalOperationStatus.SUCCEEDED,
        metrics={"sharpe": 2.10, "fitness": 1.35, "turnover": 0.22, "pnl": 80000.0},
    )
    mock_browser.simulate.side_effect = [sim_inferior, sim_improved]

    res = engine.optimize(
        candidate=champion_cand,
        initial_evaluation=initial_eval,
        initial_simulation=initial_sim,
        browser=mock_browser,
        initial_variants=[inferior_variant],
    )

    # Must have run 2 steps (did not early stop at Step 1!)
    assert res.iterations_run >= 2
    # Modeler must have been called at Step 2 to generate fresh variants
    assert mock_modeler.refine_candidate_with_llm.called
