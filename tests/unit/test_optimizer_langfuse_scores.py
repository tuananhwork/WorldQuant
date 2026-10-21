from __future__ import annotations

from unittest.mock import MagicMock, patch

from brain_research.application.optimizer import AlphaOptimizerEngine
from brain_research.domain.alpha import default_catalog
from brain_research.domain.evaluation import EvaluationPolicy
from brain_research.domain.models import (
    AlphaCandidate,
    EvaluationDecision,
    SimulationResult,
)


def test_optimizer_records_evaluation_scores_to_langfuse():
    catalog = default_catalog()
    mock_modeler = MagicMock()
    mock_modeler.refine_candidate_with_llm.return_value = [
        AlphaCandidate(
            candidate_id="cand-opt-test-opt-s1v0",
            expression="group_neutralize(ts_decay_linear(group_rank(ts_backfill(sales, 60), subindustry), 8), subindustry)",
            fingerprint="fp-opt-test-v0",
        )
    ]
    engine = AlphaOptimizerEngine(catalog=catalog, max_steps=1, modeler=mock_modeler)

    cand = AlphaCandidate(
        candidate_id="cand-opt-test",
        expression="group_neutralize(ts_decay_linear(group_rank(ts_backfill(sales, 60), subindustry), 5), subindustry)",
        fingerprint="fp-opt-test",
        lineage=["test"],
    )

    init_sim = SimulationResult(
        operation_key="sim-init-1",
        candidate_id=cand.candidate_id,
        status="SUCCEEDED",
        execution_mode="REAL",
        alpha_id="alpha-init",
        expression=cand.expression,
        metrics={"sharpe": 1.30, "fitness": 0.85, "turnover": 0.25, "pnl": 2000000.0},
    )

    init_eval = EvaluationDecision(
        candidate_id=cand.candidate_id,
        policy_version="eval-v1",
        passed=False,
        rejection_reasons=["THRESHOLD_FAILED:fitness"],
        scorecard=init_sim.metrics,
    )

    mock_browser = MagicMock()
    mock_sim_result = SimulationResult(
        operation_key="sim-var-1",
        candidate_id="cand-opt-test-opt-s1v0",
        status="SUCCEEDED",
        execution_mode="REAL",
        alpha_id="alpha-var",
        expression=cand.expression,
        metrics={"sharpe": 1.45, "fitness": 1.05, "turnover": 0.18, "pnl": 3000000.0},
    )
    mock_browser.simulate.return_value = mock_sim_result

    with patch(
        "brain_research.application.tracing.LangfuseTracer.record_score"
    ) as mock_record_score:
        engine.optimize(
            candidate=cand,
            initial_evaluation=init_eval,
            initial_simulation=init_sim,
            browser=mock_browser,
            evaluation_policy=EvaluationPolicy(
                version="eval-v1", min_sharpe=1.25, min_fitness=1.00
            ),
            run_id="run-test-trace-scores",
        )

        assert mock_record_score.called
        recorded_score_names = [
            call.kwargs.get("name") for call in mock_record_score.call_args_list
        ]
        assert "evaluation_passed" in recorded_score_names
        assert "evaluation_verdict" in recorded_score_names
        assert "sharpe_ratio" in recorded_score_names
