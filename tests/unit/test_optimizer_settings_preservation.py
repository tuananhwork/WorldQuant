"""Unit tests for preserving verified candidate simulation settings during optimization."""

from unittest.mock import MagicMock

from brain_research.domain.models import AlphaCandidate, CandidateEvaluation
from brain_research.domain.models_core import (
    CandidateStatus,
    ExecutionMode,
    ExternalOperationStatus,
)
from brain_research.domain.models_execution import SimulationResult
from brain_research.domain.run_state import GraphStateModel
from brain_research.graph.nodes.decision_promotion import _optimize_agent


def test_optimize_agent_preserves_candidate_universe_and_decay():
    """Verify that _optimize_agent preserves candidate's verified universe (e.g. TOP200) and decay (e.g. 10)."""
    cand = AlphaCandidate(
        candidate_id="cand-top200",
        expression="group_neutralize(ts_decay_linear(rank(close), 10), subindustry)",
        fingerprint="fp-top200",
        status=CandidateStatus.STATIC_VALID,
    )
    sim = SimulationResult(
        operation_key="op-top200",
        candidate_id="cand-top200",
        execution_mode=ExecutionMode.REAL,
        status=ExternalOperationStatus.SUCCEEDED,
        settings={
            "region": "USA",
            "universe": "TOP200",
            "delay": "1",
            "decay": "10",
            "neutralization": "SUBINDUSTRY",
            "truncation": "0.08",
        },
        metrics={"sharpe": 1.52, "fitness": 1.07, "turnover": 0.27, "pnl": 6700000.0},
    )
    evaluation = CandidateEvaluation(
        candidate_id="cand-top200",
        policy_version="eval-v1",
        passed=True,
        scorecard={"sharpe": 1.52, "fitness": 1.07},
        rejection_reasons=[],
    )

    state = GraphStateModel(
        run_id="run-opt-preserve",
        candidate=cand,
        simulation=sim,
        evaluation=evaluation,
        simulation_settings=sim.settings,
    )

    from brain_research.application.optimizer import OptimizationResult

    mock_engine = MagicMock()
    opt_res = OptimizationResult(
        initial_candidate=cand,
        initial_metrics={"sharpe": 1.52},
        initial_score=1.52,
        best_candidate=cand,
        best_metrics={"sharpe": 1.52},
        best_score=1.52,
        best_simulation=sim,
        best_evaluation=evaluation,
        improved=False,
        iterations_run=1,
        simulations_run=1,
        history=[],
    )
    mock_engine.optimize.return_value = opt_res

    mock_browser = MagicMock()

    node_fn = _optimize_agent(
        browser=mock_browser,
        optimizer_engine=mock_engine,
    )

    _ = node_fn(state.to_state())

    assert mock_engine.optimize.called
    kwargs = mock_engine.optimize.call_args[1]
    base_settings = kwargs.get("base_settings", {})

    # Must preserve TOP200, NOT overwrite with TOP3000!
    assert base_settings.get("universe") == "TOP200"
    # Must preserve decay=10, NOT force decay=0!
    assert base_settings.get("decay") == "10"
    # Truncation can be updated to protective 0.05
    assert base_settings.get("truncation") == "0.05"


def test_optimizer_engine_preserves_parent_simulation_decay():
    """Verify that AlphaOptimizerEngine retains parent decay setting (e.g. decay=10)
    for simulation requests even when variant AST contains ts_decay_linear.
    """
    from brain_research.application.optimizer import AlphaOptimizerEngine
    from brain_research.domain.alpha import default_catalog
    from brain_research.domain.evaluation_submission import EvaluationPolicy
    from brain_research.domain.models_execution import SimulationRequest

    catalog = default_catalog()
    mock_modeler = MagicMock()
    variant_cand = AlphaCandidate(
        candidate_id="cand-opt-var",
        expression="group_neutralize(ts_decay_linear(rank(close), 8), subindustry)",
        fingerprint="fp-opt-var",
        status=CandidateStatus.STATIC_VALID,
    )
    mock_modeler.refine_candidate_with_llm.return_value = [variant_cand]

    engine = AlphaOptimizerEngine(
        catalog=catalog,
        max_steps=1,
        min_improvement=0.01,
        modeler=mock_modeler,
    )

    base_cand = AlphaCandidate(
        candidate_id="cand-parent",
        expression="group_neutralize(ts_decay_linear(rank(close), 5), subindustry)",
        fingerprint="fp-parent",
        status=CandidateStatus.STATIC_VALID,
    )
    base_eval = CandidateEvaluation(
        candidate_id="cand-parent",
        policy_version="eval-v1",
        passed=True,
        scorecard={"sharpe": 1.30, "fitness": 1.10, "turnover": 0.20},
        rejection_reasons=[],
    )
    base_sim = SimulationResult(
        operation_key="op-parent",
        candidate_id="cand-parent",
        execution_mode=ExecutionMode.REAL,
        status=ExternalOperationStatus.SUCCEEDED,
        settings={
            "region": "USA",
            "universe": "TOP3000",
            "decay": "10",
            "truncation": "0.08",
        },
        metrics={"sharpe": 1.30, "fitness": 1.10, "turnover": 0.20, "pnl": 5000000.0},
    )

    simulated_requests: list[SimulationRequest] = []
    mock_browser = MagicMock()

    def mock_simulate(req: SimulationRequest) -> SimulationResult:
        simulated_requests.append(req)
        return SimulationResult(
            operation_key=req.operation_key,
            candidate_id=req.candidate_id,
            execution_mode=ExecutionMode.REAL,
            status=ExternalOperationStatus.SUCCEEDED,
            settings=req.settings,
            metrics={
                "sharpe": 1.35,
                "fitness": 1.15,
                "turnover": 0.18,
                "pnl": 5500000.0,
            },
        )

    mock_browser.simulate.side_effect = mock_simulate

    _ = engine.optimize(
        candidate=base_cand,
        initial_evaluation=base_eval,
        initial_simulation=base_sim,
        browser=mock_browser,
        evaluation_policy=EvaluationPolicy(version="1.0", min_sharpe=1.25),
        base_settings={
            "region": "USA",
            "universe": "TOP3000",
            "decay": "10",
            "truncation": "0.05",
        },
    )

    assert len(simulated_requests) > 0
    # The simulated request must inherit decay="10" from base_settings/parent, not get wiped to "0"
    for req in simulated_requests:
        assert req.settings.get("decay") == "10", (
            f"Expected decay='10' to be preserved, got {req.settings.get('decay')} in {req.settings}"
        )
