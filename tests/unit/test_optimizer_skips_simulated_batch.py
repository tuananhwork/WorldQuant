"""The optimizer never re-simulates the batch the near-pass candidate came from.

Live case (run33, alpha 88RqopJX): on NEAR_PASS routing the optimizer inherited the
just-simulated batch as its step-1 "variants", so step 1 re-proposed the candidate itself
and its two siblings, and only step 2 tried anything new.
"""

from __future__ import annotations

import logging
from unittest.mock import MagicMock

from brain_research.application.optimizer import AlphaOptimizerEngine
from brain_research.domain.alpha import default_catalog
from brain_research.domain.evaluation_submission import EvaluationPolicy
from brain_research.domain.models import AlphaCandidate, CandidateExperiment
from brain_research.domain.models_core import ExecutionMode, ExternalOperationStatus
from brain_research.domain.models_execution import EvaluationDecision, SimulationResult
from brain_research.domain.run_events import PROGRESS_LOGGER_NAME
from brain_research.domain.run_state import GraphStateModel
from brain_research.graph.nodes.decision_promotion import _optimize_agent


class _ProgressCapture(logging.Handler):
    """Collect progress-logger lines directly; other tests may disable propagation."""

    def __init__(self) -> None:
        super().__init__(logging.INFO)
        self.lines: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.lines.append(record.getMessage())

    def __enter__(self) -> "_ProgressCapture":
        logger = logging.getLogger(PROGRESS_LOGGER_NAME)
        self._level = logger.level
        logger.setLevel(logging.INFO)
        logger.addHandler(self)
        return self

    def __exit__(self, *exc: object) -> None:
        logger = logging.getLogger(PROGRESS_LOGGER_NAME)
        logger.removeHandler(self)
        logger.setLevel(self._level)


PARENT = "group_neutralize(rank(ts_mean(returns, 20)), subindustry)"
SIBLING = "group_neutralize(rank(ts_mean(returns, 40)), subindustry)"
FRESH = "group_neutralize(rank(ts_zscore(returns, 60)), subindustry)"


def _candidate(cid: str, expression: str) -> AlphaCandidate:
    return AlphaCandidate(
        candidate_id=cid, expression=expression, fingerprint=f"fp-{cid}"
    )


def _simulation(cid: str, sharpe: float) -> SimulationResult:
    return SimulationResult(
        operation_key=f"op-{cid}",
        candidate_id=cid,
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.SIMULATED,
        metrics={"sharpe": sharpe, "fitness": 1.3, "turnover": 0.08, "pnl": 4.9e6},
        settings={"universe": "TOP3000", "decay": "10"},
    )


def test_near_pass_optimization_spends_no_simulation_on_the_simulated_batch() -> None:
    parent = _candidate("cand-parent", PARENT)
    sibling = _candidate("cand-sibling", SIBLING)
    modeler = MagicMock()
    modeler.refine_candidate_with_llm.return_value = [_candidate("cand-fresh", FRESH)]
    engine = AlphaOptimizerEngine(
        catalog=default_catalog(), max_steps=1, modeler=modeler
    )
    browser = MagicMock()
    browser.simulate_batch.side_effect = AttributeError
    browser.simulate.side_effect = lambda req: _simulation(req.candidate_id, 1.0)
    node = _optimize_agent(browser=browser, optimizer_engine=engine)

    state = GraphStateModel(
        run_id="run-near-pass",
        candidate=parent,
        candidate_batch=[sibling, parent],
        experiments=[
            CandidateExperiment(
                candidate=sibling, simulation=_simulation("cand-sibling", 1.08)
            ),
            CandidateExperiment(
                candidate=parent, simulation=_simulation("cand-parent", 1.54)
            ),
        ],
        evaluation=EvaluationDecision(
            candidate_id=parent.candidate_id,
            policy_version="p",
            passed=False,
            scorecard={"sharpe": 1.54, "fitness": 1.38, "turnover": 0.08},
            rejection_reasons=["WQ_CHECK_FAILED:LOW_SUB_UNIVERSE_SHARPE"],
        ),
        simulation=_simulation("cand-parent", 1.54),
        evaluation_policy=EvaluationPolicy(
            version="p", min_sharpe=1.25, min_fitness=1.0
        ),
        simulation_count=2,
    ).to_state()

    node(state)

    simulated = [
        call.args[0].expression.replace(" ", "")
        for call in browser.simulate.call_args_list
    ]
    assert simulated, "the optimizer must still simulate new variants"
    assert PARENT.replace(" ", "") not in simulated
    assert SIBLING.replace(" ", "") not in simulated
    assert FRESH.replace(" ", "") in simulated


def test_each_optimizer_step_reports_where_its_variants_went() -> None:
    with _ProgressCapture() as capture:
        test_near_pass_optimization_spends_no_simulation_on_the_simulated_batch()

    steps = [line for line in capture.lines if "Optimizer step" in line]
    assert steps == [
        "Optimizer step 1/1: 1 variants proposed, 0 rejected by the contract gate, 1 simulated"
    ]


def test_optimizer_trials_carry_each_simulated_variant_with_its_lineage() -> None:
    # The optimizer's variants were simulated but never stored as candidates, so every
    # yield or lineage query missed the best-yielding channel (26% of variants at
    # Sharpe >= 1.25 in runs 31-41).
    parent = _candidate("cand-parent", PARENT)
    modeler = MagicMock()
    modeler.refine_candidate_with_llm.return_value = [_candidate("cand-fresh", FRESH)]
    engine = AlphaOptimizerEngine(
        catalog=default_catalog(), max_steps=1, modeler=modeler
    )
    browser = MagicMock()
    browser.simulate_batch.side_effect = AttributeError
    browser.simulate.side_effect = lambda req: _simulation(req.candidate_id, 1.0)
    state = GraphStateModel(
        run_id="run-trials",
        candidate=parent,
        experiments=[
            CandidateExperiment(
                candidate=parent, simulation=_simulation("cand-parent", 1.54)
            )
        ],
        evaluation=EvaluationDecision(
            candidate_id=parent.candidate_id,
            policy_version="p",
            passed=False,
            scorecard={"sharpe": 1.54, "fitness": 1.38, "turnover": 0.08},
            rejection_reasons=["WQ_CHECK_FAILED:LOW_SUB_UNIVERSE_SHARPE"],
        ),
        simulation=_simulation("cand-parent", 1.54),
        evaluation_policy=EvaluationPolicy(
            version="p", min_sharpe=1.25, min_fitness=1.0
        ),
        simulation_count=1,
    ).to_state()

    out = _optimize_agent(browser=browser, optimizer_engine=engine)(state)

    trials = out["optimizer_trials"]
    assert [t["expression"].replace(" ", "") for t in trials] == [
        FRESH.replace(" ", "")
    ]
    assert "cand-parent" in trials[0]["lineage"]
    assert trials[0]["candidate_id"].startswith("cand-parent-opt-")
