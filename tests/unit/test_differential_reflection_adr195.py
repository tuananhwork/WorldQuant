"""TDD Unit Tests for ADR-195:
Differential Lineage Reflection & Inverse Turnover Sensitivity Target.
"""

from brain_research.domain.alpha_diagnostics import _extract_failed_checks_and_cues
from brain_research.domain.models import AlphaCandidate, CandidateExperiment
from brain_research.domain.models_core import ExecutionMode, ExternalOperationStatus
from brain_research.domain.models_execution import EvaluationDecision, SimulationResult


def test_extract_failed_checks_includes_inverse_turnover_sensitivity_target() -> None:
    """Verify that _extract_failed_checks_and_cues dynamically calculates the
    maximum allowed turnover ceiling and reduction needed when Sharpe >= 1.25,
    conforming to ADR-195.
    """
    # Candidate with Sharpe 1.70, Returns 14.15%, Turnover 44.5%, Fitness 0.96
    # Target Turnover Ceiling = 0.1415 * (1.70 / 1.0)^2 = 0.4089 (40.9%)
    # Turnover Deficit = 44.5% - 40.9% = 3.6%
    scorecard = {
        "is_sharpe": 1.70,
        "is_fitness": 0.96,
        "is_turnover": 0.445,
        "is_returns": 0.1415,
        "turnover": 0.445,
        "sharpe": 1.70,
        "fitness": 0.96,
        "returns": 0.1415,
    }
    rejection_reasons = ["THRESHOLD_FAILED:fitness", "WQ_CHECK_FAILED:LOW_FITNESS"]

    cues = _extract_failed_checks_and_cues(
        scorecard=scorecard,
        rejection_reasons=rejection_reasons,
    )

    fitness_cues = [
        c
        for c in cues
        if c.get("check_name") in ("LOW_FITNESS", "THRESHOLD_FAILED:fitness")
    ]
    assert len(fitness_cues) >= 1, "Expected at least one fitness cue"
    cue = fitness_cues[0]
    diag = cue.get("economic_diagnostic", "")

    # 1. Must include mathematical turnover ceiling
    assert "Turnover ceiling" in diag
    assert "40.9%" in diag or "0.408" in diag or "40.8%" in diag

    # 2. Must state the observed excess over the ceiling, as a number, not a directive
    assert "excess over ceiling" in diag
    assert "focus" not in diag.lower()


def test_modeler_prompt_includes_differential_lineage_contrast() -> None:
    """Verify that AlphaModeler's user payload includes differential_lineage_contrast
    comparing the current candidate against the peak historical candidate in the lineage.
    """
    import json
    from unittest.mock import MagicMock

    from brain_research.agents.alpha.modeler import AlphaModeler

    modeler = AlphaModeler(catalog=None, client=MagicMock())

    peak_cand = AlphaCandidate(
        candidate_id="cand-peak",
        expression="group_neutralize(ts_decay_linear(rank(close), 5), subindustry)",
        fingerprint="fp-peak",
    )
    peak_exp = CandidateExperiment(
        experiment_id="exp-peak",
        hypothesis_id="hyp-1",
        candidate=peak_cand,
        simulation=SimulationResult(
            operation_key="op-peak",
            candidate_id=peak_cand.candidate_id,
            status=ExternalOperationStatus.SUCCEEDED,
            execution_mode=ExecutionMode.REAL,
            metrics={
                "sharpe": 1.70,
                "fitness": 0.96,
                "turnover": 0.445,
                "returns": 0.1415,
            },
        ),
        evaluation=EvaluationDecision(
            candidate_id=peak_cand.candidate_id,
            policy_version="p1",
            passed=False,
            scorecard={
                "sharpe": 1.70,
                "fitness": 0.96,
                "turnover": 0.445,
                "returns": 0.1415,
            },
            rejection_reasons=["THRESHOLD_FAILED:fitness"],
        ),
    )

    curr_cand = AlphaCandidate(
        candidate_id="cand-curr",
        expression="group_neutralize(ts_decay_linear(rank(close), 12), subindustry)",
        fingerprint="fp-curr",
    )
    curr_sim = SimulationResult(
        operation_key="op-curr",
        candidate_id=curr_cand.candidate_id,
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.REAL,
        metrics={"sharpe": 1.10, "fitness": 0.60, "turnover": 0.28, "returns": 0.081},
    )
    curr_eval = EvaluationDecision(
        candidate_id=curr_cand.candidate_id,
        policy_version="p1",
        passed=False,
        scorecard={"sharpe": 1.10, "fitness": 0.60, "turnover": 0.28, "returns": 0.081},
        rejection_reasons=["THRESHOLD_FAILED:fitness"],
    )

    sys_p, user_p = modeler._build_refinement_prompt(
        candidate=curr_cand,
        simulation=curr_sim,
        evaluation=curr_eval,
        prior_generation_batch_outcomes=[peak_exp.model_dump(mode="json")],
    )

    payload = json.loads(user_p)
    assert "differential_lineage_contrast" in payload, (
        "Expected differential_lineage_contrast in user payload"
    )
    contrast = payload["differential_lineage_contrast"]
    assert contrast.get("peak_candidate_id") == "cand-peak"
    assert (
        contrast.get("delta_sharpe") == -0.60
        or round(contrast.get("delta_sharpe", 0), 2) == -0.60
    )
    assert (
        contrast.get("delta_fitness") == -0.36
        or round(contrast.get("delta_fitness", 0), 2) == -0.36
    )
