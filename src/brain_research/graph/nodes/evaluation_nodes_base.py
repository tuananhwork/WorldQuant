"""Evaluation nodes base: _EvaluateStageBase."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

from brain_research.domain.models import (
    AlphaCandidate,
    CandidateExperiment,
    ExperimentType,
)
from brain_research.domain.models_execution import EvaluationDecision, SimulationResult
from brain_research.domain.run_state import (
    GraphState,
    GraphStateModel,
)

if TYPE_CHECKING:
    from brain_research.domain.evaluation_submission import EvaluationPolicy
    from brain_research.domain.models_core import FailureContext
    from brain_research.domain.models_execution import DiagnosticFeedback
if TYPE_CHECKING:
    from brain_research.domain.evaluation import EvaluationPolicy
    from brain_research.domain.models import CandidateExperiment
    from brain_research.domain.models_execution import (
        EvaluationDecision,
        SimulationResult,
    )

logger = logging.getLogger(__name__)


class _EvaluateStageBase:
    _: CandidateExperiment
    active_candidate: AlphaCandidate
    active_policy: EvaluationPolicy
    b_cand: AlphaCandidate
    b_checks: list[str]
    b_culprits: list[str]
    b_dec: EvaluationDecision
    b_metrics: dict[str, float]
    b_pnl: float
    b_sharpe: float
    b_sim: SimulationResult
    backlog_passed_ids: set[str]
    batch_evals: list[
        tuple[AlphaCandidate, SimulationResult, EvaluationDecision, CandidateExperiment]
    ]
    batch_evaluated_ids: set[str]
    batch_feedback: str | None
    batch_quarantined: list[str]
    batch_summary: list[dict[str, Any]]
    best_cand: AlphaCandidate
    best_comp_score: float
    best_dec: EvaluationDecision
    best_exp: CandidateExperiment
    best_fc: FailureContext | None
    best_item: tuple[
        AlphaCandidate, SimulationResult, EvaluationDecision, CandidateExperiment
    ]
    best_sc: dict[str, Any]
    best_sim: SimulationResult
    cand: AlphaCandidate
    cand_checks_summary: dict[str, str]
    cand_comp_score: float
    cand_expr_str: str
    cand_id: str
    cand_id_str: str
    cand_map: dict[str, AlphaCandidate]
    cand_pnl: float
    cand_self_corr_val: float | None
    cand_sharpe: float
    cand_units_msg: str | None
    cleaned_queue: list[dict[str, Any]]
    culprits: list[str]
    current: GraphStateModel
    decision: EvaluationDecision
    diagnostics: list[DiagnosticFeedback]
    directives: list[str]
    eval_span_obs: str
    eval_trace_ctx: dict[str, str] | None
    evaluated_candidate: AlphaCandidate
    existing_q: list[str]
    exp: CandidateExperiment
    exp_type: ExperimentType
    expr_str: str
    failed_chks: list[str]
    failure_code: str
    fc: FailureContext
    fc_val: str
    fitness_val: float | None
    hyp_id: str
    margin_val: float | None
    matching_exps: list[CandidateExperiment]
    max_dd_val: float | None
    metric_quality_issue: str | None
    new_experiment: CandidateExperiment
    new_q: list[str]
    obs_id: str | None
    output: GraphState
    parent_exp_id: str | None
    passed_backlog: list[dict[str, Any]]
    passing_evals: list[
        tuple[AlphaCandidate, SimulationResult, EvaluationDecision, CandidateExperiment]
    ]
    pol_ver: str
    primary_fail: str
    q_culprits: list[str]
    r: str
    ranked_pool: list[
        tuple[AlphaCandidate, SimulationResult, EvaluationDecision, CandidateExperiment]
    ]
    raw_cand: AlphaCandidate | None
    remote_checks: dict[str, Any]
    returns_val: float | None
    sc_chk: dict[str, Any]
    sharpe_val: float | None
    sim_m: dict[str, float]
    sim_metrics: dict[str, float]
    sim_res: SimulationResult
    simulation: SimulationResult
    single_diagnostics: list[DiagnosticFeedback]
    single_feedback: str | None
    single_self_corr_val: float | None
    state: GraphState
    target_trace_id: str | None
    turnover_val: float | None
    updated_sc: dict[str, float]
    updated_scorecard: dict[str, float]
    verdict_str: str

    def __init__(self, evaluation_agent: Any = None, browser: Any = None) -> None:
        self.evaluation_agent = evaluation_agent
        self.browser = browser
