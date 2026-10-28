"""Deterministic WQ-check repair ladder in the post-IS optimizer."""

from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock

from brain_research.application.optimizer import AlphaOptimizerEngine
from brain_research.domain.alpha import ExpressionCompiler, default_catalog
from brain_research.domain.evaluation_submission import (
    EvaluationPolicy,
    evaluate_simulation,
)
from brain_research.domain.models import AlphaCandidate
from brain_research.domain.models_core import ExecutionMode, ExternalOperationStatus
from brain_research.domain.models_execution import (
    EvaluationDecision,
    SimulationRequest,
    SimulationResult,
)

EXPR = "group_neutralize(ts_decay_linear(rank(close), 5), subindustry)"
BASE_SETTINGS = {"universe": "TOP3000", "truncation": "0.08", "decay": "4"}
POLICY = EvaluationPolicy(version="repair-test")


def _candidate() -> AlphaCandidate:
    return ExpressionCompiler(default_catalog()).compile(
        candidate_id="cand-base",
        expression=EXPR,
        hypothesis_id="hyp-1",
        lineage=["hyp-1"],
    )


def _sim(
    req_id: str, settings: dict[str, Any], fail_check: str | None
) -> SimulationResult:
    checks = [{"name": fail_check, "result": "FAIL"}] if fail_check else []
    metrics = {
        "sharpe": 1.8,
        "fitness": 1.2,
        "turnover": 0.3,
        "margin": 0.0012,
        "sub_universe_sharpe": 1.2,
    }
    return SimulationResult(
        operation_key=f"sim-{req_id}",
        candidate_id=req_id,
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.SIMULATED,
        settings=settings,
        metrics=metrics,
        metric_sets={"is": dict(metrics)},
        metrics_source="worldquant_api",
        checks=checks,
    )


def _initial(fail_check: str) -> tuple[SimulationResult, EvaluationDecision]:
    sim = _sim("cand-base", dict(BASE_SETTINGS), fail_check)
    ev = evaluate_simulation(
        policy=POLICY,
        metrics=sim.metrics,
        metric_sets=sim.metric_sets,
        metrics_source=sim.metrics_source,
        quality_grade=None,
        checks=sim.checks,
        candidate_id="cand-base",
    )
    return sim, ev


class _FakeBrowser:
    def __init__(self, passing_truncation: str | None) -> None:
        self.passing_truncation = passing_truncation
        self.requests: list[SimulationRequest] = []

    def simulate(self, req: SimulationRequest) -> SimulationResult:
        self.requests.append(req)
        ok = req.settings.get("truncation") == self.passing_truncation
        return _sim(
            req.candidate_id,
            dict(req.settings),
            None if ok else "CONCENTRATED_WEIGHT",
        )


def _run(
    browser: Any,
    modeler: MagicMock,
    initial: tuple[SimulationResult, EvaluationDecision],
    **kwargs: Any,
):
    engine = AlphaOptimizerEngine(
        catalog=default_catalog(), max_steps=2, modeler=modeler
    )
    return engine.optimize(
        candidate=_candidate(),
        initial_evaluation=initial[1],
        initial_simulation=initial[0],
        browser=browser,
        evaluation_policy=POLICY,
        base_settings=dict(BASE_SETTINGS),
        **kwargs,
    )


def test_concentrated_weight_repaired_by_truncation_ladder_before_llm() -> None:
    initial = _initial("CONCENTRATED_WEIGHT")
    assert initial[1].rejection_reasons == ["WQ_CHECK_FAILED:CONCENTRATED_WEIGHT"]
    browser = _FakeBrowser(passing_truncation="0.01")
    modeler = MagicMock()

    result = _run(browser, modeler, initial)

    assert result.improved is True
    assert result.best_evaluation is not None and result.best_evaluation.passed
    assert result.best_candidate.candidate_id == "cand-base-opt-fix2"
    assert result.best_simulation is not None
    assert result.best_simulation.settings["truncation"] == "0.01"
    assert [r.settings["truncation"] for r in browser.requests] == ["0.03", "0.01"]
    assert modeler.method_calls == []
    ladder_ids = [h["candidate_id"] for h in result.history if h["step"] == 0]
    assert "cand-base-opt-fix1" in ladder_ids and "cand-base-opt-fix2" in ladder_ids


def test_no_ladder_when_metric_threshold_also_fails() -> None:
    sim, _ = _initial("CONCENTRATED_WEIGHT")
    ev = EvaluationDecision(
        candidate_id="cand-base",
        passed=False,
        policy_version="t",
        scorecard={"sharpe": 0.5},
        rejection_reasons=[
            "THRESHOLD_FAILED:sharpe",
            "WQ_CHECK_FAILED:CONCENTRATED_WEIGHT",
        ],
    )
    browser = _FakeBrowser(passing_truncation="0.01")
    modeler = MagicMock()
    modeler.refine_candidate_with_llm.return_value = []

    _run(browser, modeler, (sim, ev))

    assert not any(
        r.candidate_id.startswith("cand-base-opt-fix") for r in browser.requests
    )


def test_ladder_respects_max_simulations() -> None:
    initial = _initial("CONCENTRATED_WEIGHT")
    browser = _FakeBrowser(passing_truncation="0.01")
    modeler = MagicMock()
    modeler.refine_candidate_with_llm.return_value = []

    result = _run(browser, modeler, initial, max_simulations=1)

    assert [r.candidate_id for r in browser.requests] == ["cand-base-opt-fix1"]
    assert result.simulations_run == 1
    assert result.improved is False


def test_ladder_runs_when_bare_check_name_duplicates_the_wq_reason() -> None:
    """The live evaluation also lists the bare check name next to the WQ reason."""
    sim, _ = _initial("CONCENTRATED_WEIGHT")
    ev = EvaluationDecision(
        candidate_id="cand-base",
        passed=False,
        policy_version="t",
        scorecard={"sharpe": 1.3, "fitness": 1.1},
        rejection_reasons=[
            "WQ_CHECK_FAILED:CONCENTRATED_WEIGHT",
            "CONCENTRATED_WEIGHT",
        ],
    )
    browser = _FakeBrowser(passing_truncation="0.03")

    result = _run(browser, MagicMock(), (sim, ev))

    assert result.improved is True
    assert [r.settings["truncation"] for r in browser.requests][:1] == ["0.03"]


def test_concentrated_weight_ladder_widens_a_narrow_universe_first() -> None:
    sim, ev = _initial("CONCENTRATED_WEIGHT")
    narrow = {"universe": "TOP200", "truncation": "0.08", "decay": "10"}
    sim = sim.model_copy(update={"settings": narrow})

    class _UniverseBrowser(_FakeBrowser):
        def simulate(self, req: SimulationRequest) -> SimulationResult:
            self.requests.append(req)
            ok = req.settings.get("universe") == "TOP3000"
            return _sim(
                req.candidate_id,
                dict(req.settings),
                None if ok else "CONCENTRATED_WEIGHT",
            )

    browser = _UniverseBrowser(passing_truncation=None)
    engine = AlphaOptimizerEngine(
        catalog=default_catalog(), max_steps=2, modeler=MagicMock()
    )
    result = engine.optimize(
        candidate=_candidate(),
        initial_evaluation=ev,
        initial_simulation=sim,
        browser=browser,
        evaluation_policy=POLICY,
        base_settings=dict(narrow),
    )

    assert result.improved is True
    assert browser.requests[0].settings["universe"] == "TOP3000"
    assert result.best_evaluation is not None and result.best_evaluation.passed
