"""The optimizer's passing winner goes through the same self-correlation gate as any alpha.

Live (run59): optimizer variant E56aRL2P passed evaluation, robustness and promotion and was
harvested with no self-correlation reading; the platform value was 0.729, above the 0.70
limit. Optimizer variants are scored by evaluate_simulation alone, so the gate the
evaluation nodes apply never ran for them.
"""

from __future__ import annotations

from unittest.mock import MagicMock

from brain_research.application.optimizer import AlphaOptimizerEngine
from brain_research.domain.alpha import default_catalog
from brain_research.domain.evaluation_submission import EvaluationPolicy
from brain_research.domain.models import AlphaCandidate, CandidateExperiment
from brain_research.domain.models_core import ExecutionMode, ExternalOperationStatus
from brain_research.domain.models_execution import EvaluationDecision, SimulationResult
from brain_research.domain.run_state import GraphStateModel
from brain_research.graph.nodes.decision_promotion import _optimize_agent

PARENT = "group_neutralize(rank(ts_mean(returns, 20)), subindustry)"
VARIANT = "group_neutralize(rank(ts_zscore(returns, 60)), subindustry)"


def _sim(cid: str, sharpe: float, fitness: float) -> SimulationResult:
    return SimulationResult(
        operation_key=f"op-{cid}",
        candidate_id=cid,
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.REAL,
        alpha_id=f"alpha-{cid}",
        metrics={
            "sharpe": sharpe,
            "fitness": fitness,
            "turnover": 0.08,
            "returns": 0.08,
        },
    )


def _optimized_evaluation(self_correlation_result: str) -> EvaluationDecision:
    parent = AlphaCandidate(
        candidate_id="cand-p", expression=PARENT, fingerprint="fp-p"
    )
    modeler = MagicMock()
    modeler.refine_candidate_with_llm.return_value = [
        AlphaCandidate(candidate_id="cand-v", expression=VARIANT, fingerprint="fp-v")
    ]
    engine = AlphaOptimizerEngine(
        catalog=default_catalog(), max_steps=1, modeler=modeler
    )
    browser = MagicMock()
    browser.simulate_batch.side_effect = AttributeError
    browser.simulate.side_effect = lambda req: _sim(req.candidate_id, 1.7, 1.25)
    browser.fetch_alpha_check.return_value = {
        "SELF_CORRELATION": {
            "name": "SELF_CORRELATION",
            "result": self_correlation_result,
            "value": 0.729,
            "limit": 0.7,
        }
    }
    state = GraphStateModel(
        run_id="run-gate",
        candidate=parent,
        experiments=[
            CandidateExperiment(candidate=parent, simulation=_sim("cand-p", 1.1, 0.8))
        ],
        evaluation=EvaluationDecision(
            candidate_id="cand-p",
            policy_version="p",
            passed=False,
            scorecard={"sharpe": 1.1, "fitness": 0.8, "turnover": 0.08},
            rejection_reasons=["THRESHOLD_FAILED:sharpe", "THRESHOLD_FAILED:fitness"],
        ),
        simulation=_sim("cand-p", 1.1, 0.8),
        evaluation_policy=EvaluationPolicy(
            version="p", min_sharpe=1.25, min_fitness=1.0
        ),
        simulation_count=1,
    ).to_state()

    out = _optimize_agent(browser=browser, optimizer_engine=engine)(state)

    return EvaluationDecision.model_validate(out["evaluation"])


def test_a_winner_above_the_self_correlation_limit_is_not_passed_on() -> None:
    decision = _optimized_evaluation("FAIL")

    assert decision.passed is False
    assert decision.scorecard.get("self_correlation") == 0.729


def test_a_winner_within_the_limit_keeps_its_pass_and_records_the_value() -> None:
    decision = _optimized_evaluation("PASS")

    assert decision.passed is True
    assert decision.scorecard.get("self_correlation") == 0.729
