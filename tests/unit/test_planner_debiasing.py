"""Unit tests verifying debiasing and operator diversity in ExperimentPlanner."""

from __future__ import annotations

from brain_research.domain.models import AlphaCandidate, Experiment
from brain_research.domain.models_core import ExecutionMode, ExternalOperationStatus
from brain_research.domain.models_execution import EvaluationDecision, SimulationResult


def _make_exp(
    exp_id: str,
    expression: str,
    *,
    hyp_id: str = "hyp-test",
    sharpe: float = 1.0,
    turnover: float = 0.5,
    fitness: float = 0.8,
    rejection_reasons: list[str] | None = None,
) -> Experiment:
    cand = AlphaCandidate(
        candidate_id=f"cand-{exp_id}",
        expression=expression,
        fingerprint=f"fp-{exp_id}",
    )
    sim = SimulationResult(
        operation_key=f"op-{exp_id}",
        candidate_id=cand.candidate_id,
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.REAL,
        metrics={"sharpe": sharpe, "turnover": turnover, "fitness": fitness},
    )
    eval_dec = EvaluationDecision(
        candidate_id=cand.candidate_id,
        policy_version="eval-v1",
        passed=False,
        rejection_reasons=rejection_reasons or [],
    )
    return Experiment(
        experiment_id=f"exp-{exp_id}",
        hypothesis_id=hyp_id,
        candidate=cand,
        simulation=sim,
        evaluation=eval_dec,
        rejection_reasons=rejection_reasons or [],
        metrics={"sharpe": sharpe, "turnover": turnover, "fitness": fitness},
    )
