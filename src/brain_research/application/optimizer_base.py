"""Optimizer base: _OptimizeRunBase."""

from __future__ import annotations

import logging
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from typing import TYPE_CHECKING, Any

from brain_research.domain.evaluation_submission import EvaluationPolicy
from brain_research.domain.models import AlphaCandidate
from brain_research.domain.models_execution import (
    EvaluationDecision,
    SimulationRequest,
    SimulationResult,
)

if TYPE_CHECKING:
    from concurrent.futures._base import Future
    from concurrent.futures.thread import ThreadPoolExecutor
    from datetime import datetime
    from typing import Sequence

    from brain_research.application.optimizer import AlphaOptimizerEngine
    from brain_research.config import Settings
if TYPE_CHECKING:
    from brain_research.domain.evaluation import EvaluationPolicy
    from brain_research.domain.models_execution import (
        EvaluationDecision,
        SimulationResult,
    )
    from brain_research.domain.models_research import (
        ResearchHypothesis,
        ResearchPacket,
    )

if TYPE_CHECKING:
    from collections.abc import Callable

    from brain_research.application.contracts import BrowserAdapter

logger = logging.getLogger(__name__)


class _OptimizeRunBase:
    app_settings: Settings
    ast_smoothing: tuple[str, int, int, list[str]] | None
    base_settings: dict[str, Any] | None
    batch: list[tuple[int, str, AlphaCandidate, dict[str, Any], SimulationRequest]]
    batch_requests: list[SimulationRequest]
    batch_sim_results: list[SimulationResult | None]
    beats: bool
    bound_candidate: AlphaCandidate | None
    browser: BrowserAdapter
    cand_pnl: float
    cand_sharpe: float
    cand_turnover: float
    candidate: AlphaCandidate
    candidate_gate: Callable[..., Any] | None
    cfg: Settings
    curr_batch_size: int
    curr_checks: list[dict[str, Any]]
    curr_failing_checks: list[str]
    curr_rejections: list[str]
    curr_sh: float
    curr_to: float
    deadline_at: datetime | None
    deadline_exceeded: bool
    early_exit_triggered: bool
    eval_policy: EvaluationPolicy
    eval_res: EvaluationDecision
    evaluation_policy: EvaluationPolicy | None
    executor: ThreadPoolExecutor
    expr_str: str
    f: Future[SimulationResult | None]
    fix_cand: AlphaCandidate
    fix_eval: EvaluationDecision
    fix_id: str
    fix_idx: int
    fix_metrics: dict[str, Any]
    fix_req: SimulationRequest
    fix_score: float
    fix_settings: dict[str, Any]
    fix_sim: SimulationResult
    futures: list[Future[SimulationResult | None]]
    gated: AlphaCandidate | None
    has_concentrated: bool
    history: list[dict[str, Any]]
    hypothesis: ResearchHypothesis | None
    initial_evaluation: EvaluationDecision
    initial_metrics: dict[str, float]
    initial_simulation: SimulationResult
    initial_variants: Sequence[str | AlphaCandidate] | None
    is_base_unpassed: bool
    is_elite_peak: bool
    is_pass_step_exit: bool
    is_variant_passed: bool
    iteration_id: str
    iterations_run: int
    iv: str | AlphaCandidate
    ladder_settings: list[dict[str, Any]]
    max_simulations: int | None
    max_steps_eff: int
    obs_id: str | None
    packet: ResearchPacket | None
    parallel_workers: int | None
    parent_decay: int | None
    prepared_variants: list[
        tuple[int, str, AlphaCandidate, dict[str, Any], SimulationRequest]
    ]
    remaining_quota: int
    repair_failed: list[str]
    req: SimulationRequest
    req_settings: dict[str, Any]
    res: SimulationResult | Sequence[SimulationResult | None] | None
    run_id: str
    step: int
    step_best_cand: AlphaCandidate
    step_best_eval: EvaluationDecision
    step_best_metrics: dict[str, float]
    step_best_score: float
    step_best_sim: SimulationResult
    step_improved: bool
    step_obs: str
    target_trace_id: str
    termination_reason: str
    used_inherited_only: bool
    var_cand: AlphaCandidate
    var_cand_id: str
    var_metrics: dict[str, float]
    var_ptr: int
    var_score: float
    variant_improved: bool
    variant_obs: str
    variants: list[str]
    verdict_str: str

    def __init__(self, owner: "AlphaOptimizerEngine") -> None:
        self.owner = owner
        self.sim_res: SimulationResult
        self.best_cand: AlphaCandidate
        self.best_metrics: dict[str, float]
        self.best_sim: SimulationResult
        self.best_eval: EvaluationDecision
        self.best_score: float
        self.improved: bool
        self.simulations_run: int
        self.variants_skipped: int
        self.batch_size: int
        self.var_idx: int
        self.var_expr: str
