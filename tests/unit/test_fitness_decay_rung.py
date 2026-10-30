"""A turnover-bound Fitness failure gets one higher-decay settings attempt.

Live (2026-10-30): three strong alphas failing Fitness at turnover 0.24-0.26 were
re-simulated at decay 20 instead of 10; Fitness rose 0.86 -> 0.98 and 0.79 -> 0.92 for two
of them. At turnover below 0.125, lower decay helped one of six and hurt three, so no
settings attempt is made there.
"""

from __future__ import annotations

from unittest.mock import MagicMock

from brain_research.application.optimizer import AlphaOptimizerEngine
from brain_research.domain.alpha import default_catalog
from brain_research.domain.evaluation_submission import EvaluationPolicy
from brain_research.domain.models import AlphaCandidate
from brain_research.domain.models_core import ExecutionMode, ExternalOperationStatus
from brain_research.domain.models_execution import EvaluationDecision, SimulationResult

EXPR = "group_neutralize(rank(ts_mean(returns, 20)), subindustry)"
BASE_SETTINGS = {
    "region": "USA",
    "universe": "TOP3000",
    "delay": "1",
    "decay": "10",
    "neutralization": "SUBINDUSTRY",
    "truncation": "0.08",
}


def _sim(cid: str, turnover: float, settings: dict[str, str]) -> SimulationResult:
    return SimulationResult(
        operation_key=f"op-{cid}",
        candidate_id=cid,
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.REAL,
        metrics={
            "sharpe": 1.7,
            "fitness": 0.86,
            "turnover": turnover,
            "returns": 0.065,
        },
        settings=settings,
    )


def _simulated_settings(turnover: float) -> list[dict[str, str]]:
    modeler = MagicMock()
    modeler.refine_candidate_with_llm.return_value = []
    engine = AlphaOptimizerEngine(
        catalog=default_catalog(), max_steps=1, modeler=modeler
    )
    cand = AlphaCandidate(
        candidate_id="cand-fit", expression=EXPR, fingerprint="fp-fit"
    )
    browser = MagicMock()
    browser.simulate_batch.side_effect = AttributeError
    calls: list[dict[str, str]] = []

    def simulate(req: object) -> SimulationResult:
        settings = dict(getattr(req, "settings", {}) or {})
        if getattr(req, "expression", "").replace(" ", "") == EXPR.replace(" ", ""):
            calls.append(settings)
        return _sim(getattr(req, "candidate_id", "x"), turnover, settings)

    browser.simulate.side_effect = simulate
    engine.optimize(
        candidate=cand,
        initial_evaluation=EvaluationDecision(
            candidate_id="cand-fit",
            policy_version="p",
            passed=False,
            scorecard={"sharpe": 1.7, "fitness": 0.86, "turnover": turnover},
            rejection_reasons=[
                "THRESHOLD_FAILED:fitness",
                "WQ_CHECK_FAILED:LOW_FITNESS",
            ],
        ),
        initial_simulation=_sim("cand-fit", turnover, BASE_SETTINGS),
        browser=browser,
        evaluation_policy=EvaluationPolicy(
            version="p", min_sharpe=1.25, min_fitness=1.0
        ),
        base_settings=BASE_SETTINGS,
        max_simulations=4,
    )
    return calls


def test_turnover_bound_fitness_failure_retries_the_expression_at_higher_decay() -> (
    None
):
    calls = _simulated_settings(turnover=0.25)

    assert any(c.get("decay") == "20" for c in calls)


def test_returns_bound_fitness_failure_gets_no_decay_attempt() -> None:
    calls = _simulated_settings(turnover=0.06)

    assert not any(c.get("decay") not in (None, "10") for c in calls)
