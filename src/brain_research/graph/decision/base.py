"""Decision service base: _ResearchDecisionStageBase."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

from brain_research.agents.alpha_agent import AlphaAgent

if TYPE_CHECKING:
    from brain_research.config import Settings
    from brain_research.llm_contracts.strategist.schemas import (
        CandidateBatchDisposition,
    )
from typing import TYPE_CHECKING

from brain_research.application.planner import (
    ExperimentPlanner,
)
from brain_research.domain.alpha import (
    ExpressionCompiler,
)
from brain_research.domain.alpha_diagnostics import (
    _extract_failed_checks_and_cues as _extract_failed_checks_and_cues,
)
from brain_research.domain.alpha_diagnostics import (
    normalize_failure_check_key as normalize_failure_check_key,
)
from brain_research.domain.models import AlphaCandidate, CandidateExperiment
from brain_research.domain.models_research import ResearchHypothesis
from brain_research.domain.run_state import (
    GraphState,
    GraphStateModel,
)
from brain_research.llm_contracts.strategist import (
    StrategicDecisionType,
    SynthesisReflectionDecision,
)

if TYPE_CHECKING:
    from brain_research.agents.alpha_agent import AlphaAgent
    from brain_research.config import Settings
    from brain_research.domain.alpha import ExpressionValidation
    from brain_research.domain.alpha_default_catalog import BrainCatalog
    from brain_research.domain.models import ExperimentPlan
    from brain_research.domain.models_research import FieldIntentMap
if TYPE_CHECKING:
    from brain_research.domain.models import CandidateExperiment
    from brain_research.domain.models_execution import (
        EvaluationDecision,
        SimulationResult,
    )
    from brain_research.domain.models_research import (
        FieldIntentMap,
        ResearchHypothesis,
    )

logger = logging.getLogger(__name__)


class _ResearchDecisionStageBase:
    active_agent: AlphaAgent
    active_hyp_id: str
    active_hypothesis: ResearchHypothesis | None
    active_target_cand: AlphaCandidate | None
    adaptive_ceiling: int
    all_dispositions: list[CandidateBatchDisposition]
    attempts: int
    batch_cand_ids: set[str | None]
    cand_expr: str
    cand_metrics: dict[str, float]
    cand_pnl: float
    cand_sh: float
    cand_to: float
    catalog: BrainCatalog
    chosen: StrategicDecisionType
    chosen_decision: StrategicDecisionType
    client: str | None
    compiled: AlphaCandidate
    compiler: ExpressionCompiler
    curr_cid: str | None
    curr_hyp_id_for_peak: str | None
    curr_rollback_attempts: dict[str, int]
    curr_sharpe: float
    current: GraphStateModel
    current_is_primary: bool
    decision_target: str
    economic_diagnosis: str
    eval_fit: float
    eval_sh: float
    exp_hid: str | None
    extra_promoted_cands: list[AlphaCandidate]
    fallback_target_id: str | None
    filtered_failed_checks: list[dict[str, Any]] | None
    fp: str
    has_candidate_optimized: bool
    has_current_batch_exp: bool
    has_subuniverse_failure: bool
    hyp_exp_count: int
    hyps_exhausted: bool
    is_candidate_viable_for_opt: bool
    is_custom_mock_planner: bool
    is_directional_pivot: bool
    is_passed: bool
    is_peak_rollback: bool
    is_promote_chosen: bool
    jump_intent_map: FieldIntentMap | None
    max_hyps: int
    min_continuation_attempts: int
    motif_attempts: dict[str, int]
    motif_count: int
    motif_sig: str
    near_pass_threshold: float
    next_cand: AlphaCandidate
    opt_rep: dict[str, Any] | None
    output: GraphState
    peak_cand_id: str
    peak_exp: CandidateExperiment | None
    peak_sharpe: float
    plan: ExperimentPlan
    preserved_batch: list[dict[str, Any]]
    preserved_queue: list[dict[str, Any]]
    primary_candidate: AlphaCandidate
    primary_exp: CandidateExperiment | None
    primary_promote_cand: AlphaCandidate | None
    primary_promote_id: str | None
    prior_hyp_exp_count: int
    promoted_from_dispositions: list[str]
    quarantined: list[str]
    reason_str: str
    refined_candidates: list[AlphaCandidate]
    refl_chosen: str | None
    refl_chosen_val: str
    reflection_decision: SynthesisReflectionDecision | None
    rest_candidates: list[AlphaCandidate]
    rollback_key: str
    s: float
    settings: Settings
    sim_m: dict[str, float]
    state: GraphState
    target_cand: AlphaCandidate | None
    target_exp: CandidateExperiment | None
    target_experiment: CandidateExperiment | None
    target_hyp_id: str | None
    target_id: str | None
    target_sh: float
    unsupported: list[str]
    updated_motif_attempts: dict[str, int]
    updated_quarantined: list[str]
    updated_rollback_attempts: dict[str, int]
    val: ExpressionValidation
    valid_dispositions: list[str]
    valid_queue: list[AlphaCandidate]
    winning_cand: AlphaCandidate | None
    winning_eval: EvaluationDecision
    winning_sim: SimulationResult

    def __init__(
        self,
        alpha_agent: AlphaAgent | None = None,
        planner: ExperimentPlanner | None = None,
    ) -> None:
        self.alpha_agent = alpha_agent
        self.planner = planner
        self.target_simulation: Any = None
        self.target_evaluation: Any = None
