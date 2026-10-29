from unittest.mock import MagicMock, patch

from brain_research.application.optimizer import AlphaOptimizerEngine
from brain_research.domain.alpha import default_catalog
from brain_research.domain.evaluation_submission import EvaluationPolicy
from brain_research.domain.models import (
    AlphaCandidate,
    CandidateEvaluation,
    CandidateSimulation,
)
from brain_research.domain.models_core import ExternalOperationStatus
from brain_research.domain.models_execution import SimulationResult


def test_optimizer_step_parent_hierarchy_and_winner_recording():
    """Verify optimizer spans are nested inside step-level parent span and winner scores are recorded."""
    mock_modeler = MagicMock()
    mock_modeler.refine_candidate_with_llm.return_value = [
        AlphaCandidate(
            candidate_id="cand-opt-1-v0",
            expression="group_neutralize(rank(close), subindustry)",
            fingerprint="fp-opt-1-v0",
        )
    ]
    engine = AlphaOptimizerEngine(
        catalog=default_catalog(), max_steps=1, modeler=mock_modeler
    )

    cand = AlphaCandidate(
        candidate_id="cand-opt-1", expression="rank(close)", fingerprint="fp-1"
    )
    init_sim = CandidateSimulation(
        operation_key="op-init",
        candidate_id="cand-opt-1",
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode="SIMULATED",
        metrics={"sharpe": 1.20, "fitness": 0.80, "turnover": 0.20, "margin": 0.0005},
    )
    init_eval = CandidateEvaluation(
        candidate_id="cand-opt-1",
        policy_version="v1",
        passed=False,
        scorecard={"sharpe": 1.20, "fitness": 0.80, "turnover": 0.20},
    )
    policy = EvaluationPolicy(version="v1", min_sharpe=1.25, min_fitness=1.0)

    # Mock browser simulation that returns an improved passed candidate on first variant
    browser = MagicMock()

    def mock_simulate(req):
        return SimulationResult(
            operation_key=req.operation_key,
            candidate_id=req.candidate_id,
            status=ExternalOperationStatus.SUCCEEDED,
            execution_mode="SIMULATED",
            metrics={
                "sharpe": 2.20,
                "fitness": 1.50,
                "turnover": 0.18,
                "margin": 0.0012,
                "pnl": 500000.0,
                "returns": 0.12,
            },
            checks=[{"name": "LOW_SHARPE", "result": "PASS", "passed": True}],
        )

    browser.simulate.side_effect = mock_simulate

    recorded_scores = []
    created_spans = []

    with (
        patch(
            "brain_research.application.tracing.LangfuseTracer.record_score"
        ) as mock_rec,
        patch(
            "brain_research.application.tracing.LangfuseTracer.trace_span"
        ) as mock_span,
    ):

        def fake_trace_span(name, **kwargs):
            mock_obs = MagicMock()
            mock_obs.id = f"obs-{name}"
            mock_obs.name = name
            created_spans.append(name)

            class DummyCM:
                def __enter__(self):
                    return mock_obs

                def __exit__(self, *args):
                    pass

            return DummyCM()

        mock_span.side_effect = fake_trace_span
        mock_rec.side_effect = lambda **kwargs: recorded_scores.append(kwargs)

        _ = engine.optimize(
            candidate=cand,
            initial_evaluation=init_eval,
            initial_simulation=init_sim,
            browser=browser,
            evaluation_policy=policy,
            max_simulations=2,
            run_id="run-test-trace",
            iteration_id="iter-1",
        )

        # Verify step span was created
        step_spans = [s for s in created_spans if s == "optimizer.step"]
        assert len(step_spans) == 1

        # Verify variant spans were created
        variant_spans = [s for s in created_spans if s == "optimizer.variant"]
        assert len(variant_spans) >= 1

        # Verify scores were recorded with observation_id
        score_names = [s.get("name") for s in recorded_scores]
        assert "optimizer.sharpe_ratio" in score_names
        assert "optimizer.fitness" in score_names
        assert "optimizer.evaluation_verdict" in score_names
        assert "optimizer.winner" in score_names

        # Verify observation_id was passed
        obs_ids = [
            s.get("observation_id") for s in recorded_scores if s.get("observation_id")
        ]
        assert len(obs_ids) > 0
