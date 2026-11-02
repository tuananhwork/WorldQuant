"""One platform timeout skips that robustness configuration instead of ending the test.

run60: the first perturbation of zq3JvKOd (Sharpe 1.39, Fitness 1.02, self-correlation 0.36)
timed out; robustness stopped with no configuration tested (NOT_TESTED) and the alpha never
reached promotion. Two timeouts still stop the test, since the platform is then likely slow.
"""

from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock

from brain_research.application.contracts import BrowserOperationTimeoutError
from brain_research.domain.alpha import default_catalog
from brain_research.domain.manager import ResearchBudget
from brain_research.domain.models import AlphaCandidate
from brain_research.domain.models_core import (
    ExecutionMode,
    ExternalOperationStatus,
    RunStatus,
)
from brain_research.domain.models_execution import EvaluationDecision, SimulationResult
from brain_research.graph.nodes.decision_promotion import _robustness_agent

EXPR = "group_neutralize(rank(ts_mean(returns, 20)), subindustry)"


def _sim(cid: str) -> SimulationResult:
    return SimulationResult(
        operation_key=f"op-{cid}",
        candidate_id=cid,
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.REAL,
        metrics={"sharpe": 1.5, "fitness": 1.2, "turnover": 0.1},
    )


def _state() -> dict[str, Any]:
    cand = AlphaCandidate(candidate_id="cand-r", expression=EXPR, fingerprint="fp-r")
    return {
        "run_id": "run-rob",
        "iteration_id": "iteration-1",
        "candidate": cand.model_dump(mode="json"),
        "candidate_id": cand.candidate_id,
        "simulation": _sim("cand-r").model_dump(mode="json"),
        "evaluation": EvaluationDecision(
            candidate_id="cand-r",
            policy_version="p",
            passed=True,
            scorecard={"sharpe": 1.5, "fitness": 1.2, "turnover": 0.1},
        ).model_dump(mode="json"),
        "status": RunStatus.RUNNING.value,
        "experiments": [],
        "research_budget": ResearchBudget().model_dump(mode="json"),
        "errors": [],
        "audit_events": [],
    }


def _simulate_calls(timeouts: int) -> int:
    browser = MagicMock()
    calls = {"n": 0}

    def simulate(req: Any) -> SimulationResult:
        calls["n"] += 1
        if calls["n"] <= timeouts:
            raise BrowserOperationTimeoutError(req.operation_key)
        return _sim(req.candidate_id)

    browser.simulate.side_effect = simulate
    _robustness_agent(browser, catalog=default_catalog())(_state())
    return calls["n"]


def test_one_timeout_skips_that_configuration_and_testing_continues() -> None:
    assert _simulate_calls(timeouts=1) > 2


def test_repeated_timeouts_still_stop_robustness() -> None:
    assert _simulate_calls(timeouts=100) == 2
