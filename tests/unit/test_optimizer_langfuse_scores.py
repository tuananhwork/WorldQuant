from __future__ import annotations

from unittest.mock import MagicMock, patch

from brain_research.application.optimizer import AlphaOptimizerEngine
from brain_research.domain.alpha import default_catalog
from brain_research.domain.evaluation_submission import EvaluationPolicy
from brain_research.domain.models import AlphaCandidate
from brain_research.domain.models_execution import EvaluationDecision, SimulationResult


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

    span_obs = MagicMock()
    span_obs.trace_id = "trace-opt-1"
    span_obs.id = "obs-opt-1"
    span_cm = MagicMock()
    span_cm.__enter__.return_value = span_obs

    with (
        patch(
            "brain_research.application.tracing.LangfuseTracer.record_score"
        ) as mock_record_score,
        patch(
            "brain_research.application.tracing.LangfuseTracer.trace_span",
            return_value=span_cm,
        ),
    ):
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
        calls = mock_record_score.call_args_list
        recorded_score_names = [call.kwargs.get("name") for call in calls]
        # Optimizer variants are their own score population, never mixed with
        # the main in-sample evaluation scores.
        assert "optimizer.evaluation_verdict" in recorded_score_names
        assert "optimizer.sharpe_ratio" in recorded_score_names
        assert "sharpe_ratio" not in recorded_score_names
        assert "evaluation_passed" not in recorded_score_names
        assert {call.kwargs.get("trace_id") for call in calls} == {"trace-opt-1"}
        assert all(call.kwargs["metadata"]["stage"] == "optimizer" for call in calls)


def test_optimizer_scores_are_skipped_without_a_variant_trace():
    """Without a variant span there is no trace to score: never fall back to the run id."""
    engine, cand, init_eval, init_sim, mock_browser = _scored_optimizer_fixture()
    with (
        patch(
            "brain_research.application.tracing.LangfuseTracer.record_score"
        ) as mock_record_score,
        patch(
            "brain_research.application.tracing.LangfuseTracer.trace_span"
        ) as mock_span,
    ):
        mock_span.return_value.__enter__.return_value = None
        engine.optimize(
            candidate=cand,
            initial_evaluation=init_eval,
            initial_simulation=init_sim,
            browser=mock_browser,
            evaluation_policy=EvaluationPolicy(
                version="eval-v1", min_sharpe=1.25, min_fitness=1.00
            ),
            run_id="run-test-no-orphan-scores",
        )
    trace_ids = {c.kwargs.get("trace_id") for c in mock_record_score.call_args_list}
    assert "run-test-no-orphan-scores" not in trace_ids
    assert not mock_record_score.called


def _scored_optimizer_fixture():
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
        metrics={"sharpe": 1.30, "fitness": 0.85, "turnover": 0.25},
    )
    init_eval = EvaluationDecision(
        candidate_id=cand.candidate_id,
        policy_version="eval-v1",
        passed=False,
        rejection_reasons=["THRESHOLD_FAILED:fitness"],
        scorecard=init_sim.metrics,
    )
    mock_browser = MagicMock()
    mock_browser.simulate.return_value = SimulationResult(
        operation_key="sim-var-1",
        candidate_id="cand-opt-test-opt-s1v0",
        status="SUCCEEDED",
        execution_mode="REAL",
        alpha_id="alpha-var",
        expression=cand.expression,
        metrics={"sharpe": 1.45, "fitness": 1.05, "turnover": 0.18},
    )
    mock_browser.simulate_batch.return_value = [mock_browser.simulate.return_value]
    return engine, cand, init_eval, init_sim, mock_browser


def test_optimizer_uses_simulate_batch_for_single_item_batch():
    """Verify optimizer uses browser.simulate_batch even when batch size is 1."""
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
        metrics={
            "sharpe": 1.45,
            "fitness": 1.05,
            "turnover": 0.18,
            "returns": 0.08,
            "margin": 0.0012,
            "pnl": 3000000.0,
        },
    )
    mock_browser.simulate_batch.return_value = [mock_sim_result]

    engine.optimize(
        candidate=cand,
        initial_evaluation=init_eval,
        initial_simulation=init_sim,
        browser=mock_browser,
        evaluation_policy=EvaluationPolicy(
            version="eval-v1", min_sharpe=1.25, min_fitness=1.00
        ),
        run_id="run-test-batch-sim",
        max_simulations=1,
    )

    # Must call simulate_batch, not fallback simulate
    assert mock_browser.simulate_batch.called
    assert mock_browser.simulate.call_count == 0


def test_optimizer_variant_span_records_returns_turnover_margin():
    """Verify optimizer.variant span output contains full metrics: returns, turnover, and margin."""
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
        metrics={
            "sharpe": 1.45,
            "fitness": 1.05,
            "turnover": 0.18,
            "returns": 0.085,
            "margin": 0.0015,
            "pnl": 3000000.0,
        },
    )
    mock_browser.simulate_batch.return_value = [mock_sim_result]

    captured_updates = []

    class MockSpan:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def update(self, output=None, metadata=None, **_kwargs):
            if output:
                captured_updates.append(output)

    with patch(
        "brain_research.application.tracing.LangfuseTracer.trace_span",
        return_value=MockSpan(),
    ):
        engine.optimize(
            candidate=cand,
            initial_evaluation=init_eval,
            initial_simulation=init_sim,
            browser=mock_browser,
            evaluation_policy=EvaluationPolicy(
                version="eval-v1", min_sharpe=1.25, min_fitness=1.00
            ),
            run_id="run-test-span-metrics",
            max_simulations=1,
        )

    variant_updates = [
        u for u in captured_updates if u.get("candidate_id") == "cand-opt-test-opt-s1v0"
    ]
    assert len(variant_updates) >= 1
    v_out = variant_updates[0]
    assert v_out.get("returns") == 0.085
    assert v_out.get("turnover") == 0.18
    assert v_out.get("margin") == 0.0015
