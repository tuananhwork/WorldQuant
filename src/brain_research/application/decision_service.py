"""Research decision, optimization, robustness, promotion, and submission nodes."""

from __future__ import annotations

import logging
import re
from typing import TYPE_CHECKING, Any, cast

from brain_research.agents.alpha_agent import AlphaAgent
from brain_research.domain.policy_thresholds import resolve_policy_thresholds
from brain_research.llm_contracts.base import LLMClientProtocol

if TYPE_CHECKING:
    from brain_research.config import Settings
from brain_research.application.pipeline_contracts import (
    FieldIntentMapper,
)
from brain_research.application.planner import (
    ExperimentPlanner,
    detect_stagnation,
)
from brain_research.application.routing_policy import (
    evaluation_belongs_to_candidate,
    optimizer_route,
)
from brain_research.domain.alpha import (
    ExpressionCompiler,
    default_catalog,
)
from brain_research.domain.alpha import (
    _extract_failed_checks_and_cues as _extract_failed_checks_and_cues,
)
from brain_research.domain.alpha import (
    normalize_failure_check_key as normalize_failure_check_key,
)
from brain_research.domain.models import (
    AlphaCandidate,
    CandidateExperiment,
    CandidateStatus,
    ExperimentDecision,
    ExperimentType,
    ResearchHypothesis,
    RunStatus,
    StrategicDecisionType,
    StrategicDirective,
    SynthesisReflectionDecision,
)
from brain_research.graph.nodes.common import (
    _candidate_is_noop_for_current_request,
    _with_event,
    extract_quarantine_culprits,
    is_quarantine_trigger_failure,
    safe_candidate_id,
)
from brain_research.graph.nodes.decision_promotion import (
    _browser_submit,
    _optimize_agent,
    _promotion_agent,
    _robustness_agent,
    _submit_preflight_full,
)
from brain_research.graph.nodes.evaluation_nodes import (
    _analyze,
)
from brain_research.graph.state import (
    GraphState,
    GraphStateModel,
    bound_errors,
    make_terminal_summary,
    pipeline_mode_for_run,
)
from brain_research.graph.workflow import (
    _run_budget_expired,
    next_iteration_id,
)

logger = logging.getLogger(__name__)

TERMINAL_STATUSES: set[str] = {
    RunStatus.PAUSED.value,
    RunStatus.BLOCKED.value,
    RunStatus.NEEDS_REVIEW.value,
    RunStatus.FAILED.value,
    RunStatus.RATE_LIMITED.value,
    RunStatus.AUTH_REQUIRED.value,
    RunStatus.UNKNOWN_EXTERNAL_RESULT.value,
    RunStatus.COMPLETED.value,
    RunStatus.COMPLETED_WITHOUT_SUBMISSION.value,
}


def _resolve_status_for_running(current: GraphStateModel) -> str:
    """Preserve terminal or paused status instead of overwriting with RUNNING."""
    status_val = (
        current.status.value
        if hasattr(current.status, "value")
        else str(current.status)
    )
    if status_val in TERMINAL_STATUSES:
        return status_val
    return RunStatus.RUNNING.value


def compute_motif_signature(expression: str) -> str:
    """ADR-196: Compute structural signature of expression by normalizing numeric parameters."""
    if not expression:
        return ""
    normalized = re.sub(r"[0-9]+(.[0-9]+)?", "N", expression)
    normalized = re.sub(r"s+", "", normalized)
    return normalized


def compute_refinement_depth(lineage: list[str]) -> int:
    """Count the number of refinement steps in candidate lineage."""
    return sum(
        1
        for step in lineage
        if isinstance(step, str)
        and ("refine" in step.lower() or "llm_refinement" in step.lower())
        and not (
            step.lower().startswith("cand") or step.lower().startswith("candidate")
        )
    )


def compute_adaptive_rollback_ceiling(
    peak_exp: CandidateExperiment | dict[str, Any] | None,
    settings: Settings | None = None,
) -> int:
    """Compute dynamic rollback attempt ceiling based on peak candidate performance tier (7-5-4-3).

    Tiers:
    - Tier 1 (Near-Pass / High-Conviction): Peak Sharpe >= 1.20 OR PnL > $2,000,000 -> ceiling = 7
    - Tier 2 (Moderate Potential): 1.00 <= Peak Sharpe < 1.20 OR PnL > $1,000,000 -> ceiling = 5
    - Tier 3 (Standard Signal): 0.80 <= Peak Sharpe < 1.00 -> ceiling = 4
    - Tier 4 (Degraded / Low Signal): Peak Sharpe < 0.80 -> ceiling = 3
    """
    if settings is None:
        from brain_research.config import load_settings

        settings = load_settings()

    low_ceiling = getattr(settings, "circuit_breaker_rollback_ceiling_low", 3)
    standard_ceiling = getattr(settings, "circuit_breaker_rollback_ceiling_standard", 4)
    moderate_ceiling = getattr(settings, "circuit_breaker_rollback_ceiling_moderate", 5)
    near_pass_ceiling = getattr(
        settings, "circuit_breaker_rollback_ceiling_near_pass", 7
    )

    if peak_exp is None:
        return low_ceiling

    metrics: dict[str, Any] = {}
    if isinstance(peak_exp, dict):
        metrics = dict(peak_exp.get("metrics") or {})
        if not metrics and peak_exp.get("simulation"):
            sim = peak_exp["simulation"]
            if isinstance(sim, dict):
                metrics = dict(sim.get("metrics") or {})
            elif hasattr(sim, "metrics"):
                metrics = dict(sim.metrics or {})
    else:
        metrics = dict(getattr(peak_exp, "metrics", {}) or {})
        if not metrics and getattr(peak_exp, "simulation", None) is not None:
            sim = getattr(peak_exp, "simulation")
            if isinstance(sim, dict):
                metrics = dict(sim.get("metrics") or {})
            elif hasattr(sim, "metrics"):
                metrics = dict(sim.metrics or {})

    try:
        raw_sharpe = metrics.get("sharpe")
        sharpe = float(raw_sharpe if raw_sharpe is not None else -999.0)
    except TypeError, ValueError:
        sharpe = -999.0

    try:
        raw_pnl = metrics.get("pnl")
        pnl = float(raw_pnl if raw_pnl is not None else 0.0)
    except TypeError, ValueError:
        pnl = 0.0

    if sharpe >= 1.20 or pnl > 2_000_000.0:
        return near_pass_ceiling
    if (1.00 <= sharpe < 1.20) or pnl > 1_000_000.0:
        return moderate_ceiling
    if 0.80 <= sharpe < 1.00:
        return standard_ceiling
    return low_ceiling


def _near_pass_shortcut_blocked(current: GraphStateModel) -> bool:
    """[GUARD:CIRCUIT_BREAKERS] Cases where existing breakers/crossover must decide first."""
    candidate = current.candidate
    if candidate is None:
        return False
    # Motif attempted >= 2 times without passing: the motif circuit breaker pivots.
    motif_sig = compute_motif_signature(candidate.expression)
    if motif_sig and (current.motif_attempts or {}).get(motif_sig, 0) >= 2:
        return True
    # Local optimization already tried: crossover / strategist handle escape.
    if any(
        isinstance(item, str)
        and ("-opt-" in item or "LOCAL_OPTIMIZATION" in item or "mutation" in item)
        for item in (candidate.lineage or [])
    ):
        return True
    # Severe negative drift on a stagnant history: pivot instead of sign inversion.
    sharpe = float(
        ((current.simulation.metrics if current.simulation else {}) or {}).get(
            "sharpe", 0.0
        )
        or 0.0
    )
    return sharpe < 0.0 and detect_stagnation(current.experiments)


def _promote_experiment(
    current: GraphStateModel, candidate_id: str | None
) -> CandidateExperiment | None:
    """Experiment of ``candidate_id`` whose evaluation passed (None otherwise)."""
    if not candidate_id:
        return None
    for exp in current.experiments:
        if (
            exp.candidate.candidate_id == candidate_id
            and exp.evaluation is not None
            and exp.evaluation.passed
        ):
            return exp
    return None


def _is_valid_promote_target(
    current: GraphStateModel, candidate_id: str | None
) -> bool:
    """[GUARD:PROMOTE_TARGET] Only candidates with a passed, belonging evaluation."""
    if not candidate_id:
        return False
    if (
        current.candidate is not None
        and current.candidate.candidate_id == candidate_id
        and current.evaluation is not None
        and current.evaluation.passed
        and evaluation_belongs_to_candidate(current)
    ):
        return True
    return _promote_experiment(current, candidate_id) is not None


class _ResearchDecisionStage:
    """Phase state for one _inner_research_decision_impl pass (method-object form of the former function)."""

    def __init__(
        self,
        alpha_agent: AlphaAgent | None = None,
        planner: ExperimentPlanner | None = None,
    ) -> None:
        self.alpha_agent = alpha_agent
        self.planner = planner
        self.target_simulation: Any = None
        self.target_evaluation: Any = None

    def run(self, state: GraphState) -> GraphState:
        self.state = state
        self.current = GraphStateModel.from_state(self.state)
        for phase in (
            self._guard_budget,
            self._route_by_policy,
            self._motif_circuit_breaker,
            self._run_injected_planner,
        ):
            early = phase()
            if early is not None:
                return early
        self.active_agent = self.alpha_agent or AlphaAgent(
            generator=cast(Any, None), catalog=self.current.catalog or default_catalog()
        )

        self.client = getattr(self.active_agent, "client", None)
        if self.client is None and hasattr(self.active_agent, "generator"):
            self.client = getattr(
                getattr(self.active_agent, "generator"), "client", None
            )
        if type(self.client).__name__ == "MagicMock" and not isinstance(
            self.client, LLMClientProtocol
        ):
            self.client = None

        for phase in (
            self._transition_evaluated_candidate,
            self._consume_queue_without_llm,
        ):
            early = phase()
            if early is not None:
                return early
        self._reflect_with_strategist()

        self._default_reflection_decision()

        for phase in (
            self._handle_promote,
            self._handle_remap_fields,
            self._handle_abandon,
            self._handle_new_hypothesis,
        ):
            early = phase()
            if early is not None:
                return early
        self._resolve_target_candidate()

        for phase in (
            self._apply_peak_rollback,
            self._handle_no_target,
            self._check_hypothesis_continuation,
            self._align_target_with_state,
        ):
            early = phase()
            if early is not None:
                return early
        self._refine_target()

        for phase in (
            self._promote_winning_candidate,
            self._motif_budget_check,
            self._route_viable_for_optimizer,
            self._handle_directional_pivot,
            self._consume_queue_after_refine,
            self._emit_refined_candidates,
        ):
            early = phase()
            if early is not None:
                return early
        return self._emit_no_candidates()

    def _guard_budget(self) -> GraphState | None:
        """Block the decision when the run duration budget is exhausted."""
        if _run_budget_expired(self.current):
            self.output = _with_event(
                self.current,
                "research_decision",
                "BUDGET_EXCEEDED",
                budget="duration",
            )
            self.output["status"] = RunStatus.BLOCKED.value
            self.output["errors"] = bound_errors(
                [*self.current.errors, "run duration budget exceeded before decision"]
            )
            return self.output
        return None

    def _route_by_policy(self) -> GraphState | None:
        """Deterministic routing of passed and near-pass candidates to the optimizer. [[POLICY:ROUTING] Deterministic short-circuit: passed and near-pass candidates are routed by policy, so the strategist LLM is not consulted for them.]"""
        from brain_research.config import load_settings as _load_routing_settings

        if (
            self.current.candidate is not None
            and self.current.evaluation is not None
            and self.current.evaluation.passed
            and evaluation_belongs_to_candidate(self.current)
        ):
            self.output = _with_event(
                self.current,
                "research_decision",
                "DECISION_MADE",
                decision=ExperimentDecision.PROMOTE.value,
                reason="PASSED_ROUTE_TO_OPTIMIZER",
                candidate_id=self.current.candidate.candidate_id,
            )
            self.output.update(
                {
                    "research_decision": ExperimentDecision.PROMOTE.value,
                    "research_decision_reason": "PASSED_ROUTE_TO_OPTIMIZER",
                    "candidate": self.current.candidate.model_dump(mode="json"),
                    "candidate_id": self.current.candidate.candidate_id,
                    "next_candidate_queued": False,
                    "status": _resolve_status_for_running(self.current),
                    "workflow_mode": "exploitation",
                    "parent_candidate": self.current.candidate.model_dump(mode="json"),
                }
            )
            return self.output
        if (
            self.current.candidate is not None
            and optimizer_route(self.current, _load_routing_settings()) == "NEAR_PASS"
            and not _near_pass_shortcut_blocked(self.current)
        ):
            self.output = _with_event(
                self.current,
                "research_decision",
                "DECISION_MADE",
                decision="NEAR_PASS_OPTIMIZE",
                reason="NEAR_PASS_ROUTE_TO_OPTIMIZER",
                candidate_id=self.current.candidate.candidate_id,
            )
            self.output.update(
                {
                    "research_decision": None,
                    "research_decision_reason": "NEAR_PASS_ROUTE_TO_OPTIMIZER",
                    "candidate": self.current.candidate.model_dump(mode="json"),
                    "candidate_id": self.current.candidate.candidate_id,
                    "status": _resolve_status_for_running(self.current),
                }
            )
            return self.output
        return None

    def _motif_circuit_breaker(self) -> GraphState | None:
        """Pivot to a new hypothesis when a motif keeps failing evaluation. [ADR-196: Motif Stagnation Circuit Breaker]"""
        self.cand_expr = (
            self.current.candidate.expression if self.current.candidate else ""
        )
        self.motif_sig = compute_motif_signature(self.cand_expr)
        self.motif_attempts = dict(self.current.motif_attempts or {})
        self.motif_count = (
            self.motif_attempts.get(self.motif_sig, 0) if self.motif_sig else 0
        )
        self.is_passed = bool(
            self.current.evaluation and self.current.evaluation.passed
        )

        if self.motif_sig and self.motif_count >= 2 and not self.is_passed:
            logger.info(
                "[CircuitBreaker] Motif '%s' attempted %d times without passing evaluation. Triggering NEW_HYPOTHESIS.",
                self.motif_sig[:60],
                self.motif_count,
            )
            self.output = _with_event(
                self.current,
                "research_decision",
                "DECISION_MADE",
                decision=ExperimentDecision.NEW_HYPOTHESIS.value,
                reason="MOTIF_STAGNATION_CIRCUIT_BREAKER_TRIGGERED",
                candidate_id=self.current.candidate.candidate_id
                if self.current.candidate
                else None,
            )
            self.output.update(
                {
                    "research_decision": ExperimentDecision.NEW_HYPOTHESIS.value,
                    "research_decision_reason": "MOTIF_STAGNATION_CIRCUIT_BREAKER_TRIGGERED",
                    "candidate": self.current.candidate.model_dump(mode="json")
                    if self.current.candidate
                    else None,
                    "candidate_id": self.current.candidate.candidate_id
                    if self.current.candidate
                    else None,
                    "motif_attempts": self.motif_attempts,
                    "status": _resolve_status_for_running(self.current),
                }
            )
            return self.output
        return None

    def _run_injected_planner(self) -> GraphState | None:
        """Handle explicitly injected (non-default) experiment planners. [1. Pure LLM Cognitive Evolution: Inversion and Decay tuning are handled via Strategist and Modeler reasoning 2. Handle Explicit Planner Invocations (e.g. JumpPlanner injected in tests)]"""
        self.is_custom_mock_planner = self.planner is not None and not isinstance(
            self.planner, ExperimentPlanner
        )
        if (
            self.is_custom_mock_planner
            and self.planner is not None
            and self.current.current_hypothesis is not None
        ):
            self._plan_with_injected_planner()
            early = self._compile_injected_plan()
            if early is not None:
                return early
        return None

    def _transition_evaluated_candidate(self) -> GraphState | None:
        """Move an already-evaluated, un-simulated candidate to a new hypothesis."""
        if (
            self.current.candidate
            and self.current.candidate.status == CandidateStatus.EVALUATED
            and self.current.simulation is None
            and self.current.evaluation is None
            and self.current.research_decision is None
            and self.client is None
        ):
            self.output = _with_event(
                self.current,
                "research_decision",
                "DECISION_MADE",
                decision=ExperimentDecision.NEW_HYPOTHESIS.value,
                reason="CANDIDATE_EVALUATED_TRANSITION_NEW_HYPOTHESIS",
            )
            self.output["research_decision"] = ExperimentDecision.NEW_HYPOTHESIS.value
            self.output["research_decision_reason"] = (
                "CANDIDATE_EVALUATED_TRANSITION_NEW_HYPOTHESIS"
            )
            self.output["candidate_batch"] = []
            self.output["candidate_queue"] = []
            self.output["next_candidate_queued"] = False
            self.output["reflection_directives"] = []
            self.output["diagnostic_culprits"] = []
            self.output["failure_context"] = None
            self.output["status"] = _resolve_status_for_running(self.current)
            return self.output
        return None

    def _consume_queue_without_llm(self) -> GraphState | None:
        """Consume the candidate queue first when no LLM client is available. [When candidate queue is non-empty and no LLM client is available, consume queue first]"""
        self.cand_pnl = float(
            (
                (self.current.simulation.metrics if self.current.simulation else {})
                or {}
            ).get("pnl", 0.0)
            or 0.0
        )
        if (
            self.current.candidate_queue
            and self.client is None
            and self.cand_pnl < 200000.0
        ):
            self.compiler = ExpressionCompiler(
                self.current.catalog or default_catalog()
            )
            self.valid_queue = [
                AlphaCandidate.model_validate(q) if isinstance(q, dict) else q
                for q in self.current.candidate_queue
                if self.compiler.validate(
                    (
                        AlphaCandidate.model_validate(q) if isinstance(q, dict) else q
                    ).expression
                ).valid
            ]
            if self.valid_queue:
                self.next_cand = self.valid_queue[0]
                self.output = _with_event(
                    self.current,
                    "research_decision",
                    "DECISION_MADE",
                    decision=ExperimentDecision.CONTINUE_HYPOTHESIS.value,
                    reason="NEXT_CANDIDATE_FROM_QUEUE",
                    candidate_id=self.next_cand.candidate_id,
                )
                self.output.update(
                    {
                        "research_decision": ExperimentDecision.CONTINUE_HYPOTHESIS.value,
                        "research_decision_reason": "NEXT_CANDIDATE_FROM_QUEUE",
                        "candidate": self.next_cand.model_dump(mode="json"),
                        "candidate_id": self.next_cand.candidate_id,
                        "candidate_batch": [],
                        "candidate_queue": [
                            c.model_dump(mode="json")
                            if hasattr(c, "model_dump")
                            else cast(dict[str, Any], c)
                            for c in self.valid_queue[1:]
                        ],
                        "simulation": cast(Any, None),
                        "evaluation": cast(Any, None),
                        "submission_request": cast(Any, None),
                        "next_candidate_queued": True,
                        "iteration_id": next_iteration_id(self.current.iteration_id),
                        "peak_candidate_rollback_attempts": dict(
                            self.current.peak_candidate_rollback_attempts or {}
                        ),
                        "status": _resolve_status_for_running(self.current),
                    }
                )
                return self.output
        return None

    def _reflect_with_strategist(self) -> None:
        """Ask the strategist for a reflection decision. [4. Invoke LLM Strategist for Synthesis Reflection]"""
        self.reflection_decision: SynthesisReflectionDecision | None = None
        if hasattr(self.active_agent, "reflect_and_decide_strategy"):
            try:
                self.filtered_failed_checks = (
                    [
                        chk
                        for chk in (self.current.simulation.checks or [])
                        if isinstance(chk, dict)
                        and (
                            str(chk.get("result", "")).upper()
                            in ("FAIL", "FAILED", "ERROR")
                            or chk.get("passed") is False
                        )
                    ]
                    if self.current.simulation
                    else None
                )

                self.reflection_decision = (
                    self.active_agent.reflect_and_decide_strategy(
                        candidate=self.current.candidate,
                        candidate_batch=self.current.candidate_batch,
                        simulation=self.current.simulation,
                        simulation_batch=self.current.simulation_batch,
                        evaluation=self.current.evaluation,
                        failed_checks=self.filtered_failed_checks,
                        rejection_reasons=self.current.evaluation.rejection_reasons
                        if self.current.evaluation
                        else None,
                        experiments=self.current.experiments,
                        hypothesis=self.current.current_hypothesis,
                        hypotheses=self.current.hypotheses,
                        packet=self.current.research_packet,
                        policy=self.current.policy,
                        catalog=self.current.catalog or default_catalog(),
                        excluded_field_names=self.current.excluded_field_names,
                        reflection_directives=self.current.reflection_directives,
                        diagnostic_culprits=self.current.diagnostic_culprits,
                        quarantined_fields=self.current.quarantined_fields,
                    )
                )
            except Exception:
                self.reflection_decision = None

    def _default_reflection_decision(self) -> None:
        """Build a deterministic reflection decision when the strategist gave none."""
        if self.reflection_decision is None or not isinstance(
            self.reflection_decision, SynthesisReflectionDecision
        ):
            # Deterministic fallback when strategist is unavailable or unconfigured
            self.cand_metrics = (
                self.current.simulation.metrics if self.current.simulation else {}
            ) or {}
            self.cand_sh = float(self.cand_metrics.get("sharpe", 0.0) or 0.0)
            self.cand_pnl = float(self.cand_metrics.get("pnl", 0.0) or 0.0)
            self.has_subuniverse_failure = bool(
                self.current.evaluation
                and any(
                    "SUB_UNIVERSE" in str(r).upper()
                    for r in (self.current.evaluation.rejection_reasons or [])
                )
            )
            if self.current.evaluation is not None and self.current.evaluation.passed:
                self.chosen_decision = StrategicDecisionType.PROMOTE
                self.economic_diagnosis = f"Candidate passed all evaluation checks (Sharpe {self.cand_sh:.2f}, PnL ${self.cand_pnl:,.0f}); promoting to submission pipeline."
            elif self.current.candidate is not None:
                self.chosen_decision = StrategicDecisionType.DEEP_REFINE
                self.economic_diagnosis = (
                    "Candidate failed evaluation; initiating strategic refinement."
                )
            else:
                self.chosen_decision = StrategicDecisionType.NEW_HYPOTHESIS
                self.economic_diagnosis = (
                    "No candidate available; transitioning to new hypothesis."
                )

            self.peak_exp = None
            self.peak_sharpe = -999.0
            for exp in self.current.experiments:
                if exp.candidate:
                    self.s = float((exp.metrics or {}).get("sharpe", -999.0) or -999.0)
                    if self.s > self.peak_sharpe:
                        self.peak_sharpe = self.s
                        self.peak_exp = exp
            self.curr_sharpe = float(
                (
                    self.current.simulation.metrics if self.current.simulation else {}
                ).get("sharpe", -999.0)
                or -999.0
            )
            self.fallback_target_id: str | None = None
            if (
                self.peak_exp
                and self.peak_exp.candidate
                and self.peak_sharpe >= 0.80
                and self.peak_sharpe > self.curr_sharpe + 0.4
            ):
                self.fallback_target_id = self.peak_exp.candidate.candidate_id
            else:
                self.fallback_target_id = (
                    self.current.candidate.candidate_id
                    if self.current.candidate
                    else None
                )

            self.reflection_decision = SynthesisReflectionDecision(
                economic_diagnosis=self.economic_diagnosis,
                chosen_decision=self.chosen_decision,
                target_candidate_id=self.fallback_target_id,
                confidence_score=0.85,
                strategic_directives=[
                    StrategicDirective(
                        action="Optimize expression to satisfy policy thresholds",
                        intended_improvement="Sharpe / Fitness / Turnover",
                    )
                ],
            )

    def _handle_promote(self) -> GraphState | None:
        """Apply a PROMOTE strategist decision (primary and batch dispositions). [5. Pure Harness Execution based on Strategist Decision]"""
        assert self.reflection_decision is not None
        self.chosen = self.reflection_decision.chosen_decision

        # 5.1 PROMOTE (with multi-candidate batch disposition support)
        # [GUARD:PROMOTE_TARGET] Drop PROMOTE dispositions / targets without a passed evaluation.
        self._select_promote_targets()

        early = self._emit_promote_decision()
        if early is not None:
            return early
        return None

    def _handle_remap_fields(self) -> GraphState | None:
        """Apply a REMAP_FIELDS strategist decision. [5.2 REMAP_FIELDS (ADR-206)]"""
        assert self.reflection_decision is not None
        if self.chosen == StrategicDecisionType.REMAP_FIELDS:
            self.quarantined = list(
                getattr(self.reflection_decision, "quarantined_concept_fields", [])
                or []
            )
            if not self.quarantined and getattr(
                self.current, "diagnostic_culprits", None
            ):
                self.quarantined = list(self.current.diagnostic_culprits)
            # A model assertion is not measured evidence. Only catalog-invalid fields
            # can be restricted here until controlled-measurement evidence is wired.
            self.catalog = self.current.catalog or default_catalog()
            self.unsupported = [
                name
                for name in self.quarantined
                if name not in self.catalog.field_names
            ]
            if self.quarantined and not self.unsupported:
                self.output = _with_event(
                    self.current,
                    "research_decision",
                    "QUARANTINE_DEFERRED",
                    reason="QUARANTINE_EVIDENCE_REQUIRED",
                    proposed_fields=self.quarantined,
                )
                self.output["research_decision"] = "REMAP_FIELDS"
                self.output["research_decision_reason"] = "QUARANTINE_EVIDENCE_REQUIRED"
                self.output["quarantined_fields"] = list(
                    self.current.quarantined_fields or []
                )
                self.output["data_cartography_contract"] = None
                self.output["cartography_context_hash"] = None
                self.output["status"] = _resolve_status_for_running(self.current)
                self.output["candidate_batch"] = []
                self.output["candidate_queue"] = []
                self.output["next_candidate_queued"] = False
                return self.output
            self.quarantined = self.unsupported
            self.updated_quarantined = list(
                dict.fromkeys(
                    [*(self.current.quarantined_fields or []), *self.quarantined]
                )
            )
            self.output = _with_event(
                self.current,
                "research_decision",
                "DECISION_MADE",
                decision="REMAP_FIELDS",
                reason="STRATEGIST_CHOSE_REMAP_FIELDS",
                economic_diagnosis=self.reflection_decision.economic_diagnosis,
                quarantined_fields=self.updated_quarantined,
            )
            self.output["research_decision"] = "REMAP_FIELDS"
            self.output["research_decision_reason"] = "STRATEGIST_CHOSE_REMAP_FIELDS"
            self.output["quarantined_fields"] = self.updated_quarantined
            self.output["data_cartography_contract"] = None
            self.output["cartography_context_hash"] = None
            self.output["candidate_batch"] = []
            self.output["candidate_queue"] = []
            self.output["next_candidate_queued"] = False
            self.output["status"] = _resolve_status_for_running(self.current)
            return self.output
        return None

    def _handle_abandon(self) -> GraphState | None:
        """Apply an ABANDON strategist decision. [5.3 ABANDON]"""
        assert self.reflection_decision is not None
        if self.chosen == StrategicDecisionType.ABANDON:
            self.output = _with_event(
                self.current,
                "research_decision",
                "DECISION_MADE",
                decision=ExperimentDecision.ABANDON.value,
                reason="STRATEGIST_CHOSE_ABANDON",
                economic_diagnosis=self.reflection_decision.economic_diagnosis,
            )
            self.output["research_decision"] = ExperimentDecision.ABANDON.value
            self.output["research_decision_reason"] = "STRATEGIST_CHOSE_ABANDON"
            self.output["candidate_batch"] = []
            self.output["candidate_queue"] = []
            self.output["next_candidate_queued"] = False
            self.output["status"] = RunStatus.COMPLETED_WITHOUT_SUBMISSION.value
            self.output["terminal_summary"] = make_terminal_summary(
                self.current,
                terminal_gate="research_decision",
                terminal_reason="STRATEGIST_CHOSE_ABANDON",
                candidate_disposition=(
                    self.current.candidate.status.value
                    if self.current.candidate
                    else None
                ),
                decision=ExperimentDecision.ABANDON.value,
                metrics_completeness=(
                    "complete" if self.current.simulation else "none"
                ),
            ).model_dump(mode="json")
            return self.output
        return None

    def _handle_new_hypothesis(self) -> GraphState | None:
        """Apply a NEW_HYPOTHESIS strategist decision. [5.3 NEW_HYPOTHESIS]"""
        assert self.reflection_decision is not None
        if self.chosen == StrategicDecisionType.NEW_HYPOTHESIS:
            self.max_hyps = (
                self.current.research_goal.max_hypotheses
                if self.current.research_goal
                else 3
            )
            self.hyps_exhausted = len(self.current.hypotheses) >= self.max_hyps

            if self.hyps_exhausted and not self.current.hypothesis_queue:
                self.output = _with_event(
                    self.current,
                    "research_decision",
                    "DECISION_MADE",
                    decision=ExperimentDecision.ABANDON.value,
                    reason="ALL_HYPOTHESES_EXHAUSTED",
                    economic_diagnosis=self.reflection_decision.economic_diagnosis,
                )
                self.output["research_decision"] = ExperimentDecision.ABANDON.value
                self.output["research_decision_reason"] = "ALL_HYPOTHESES_EXHAUSTED"
                self.output["candidate_batch"] = []
                self.output["candidate_queue"] = []
                self.output["next_candidate_queued"] = False
                self.output["status"] = RunStatus.COMPLETED_WITHOUT_SUBMISSION.value
                self.output["terminal_summary"] = make_terminal_summary(
                    self.current,
                    terminal_gate="research_decision",
                    terminal_reason="ALL_HYPOTHESES_EXHAUSTED",
                    candidate_disposition=(
                        self.current.candidate.status.value
                        if self.current.candidate
                        else None
                    ),
                    decision=ExperimentDecision.ABANDON.value,
                    metrics_completeness=(
                        "complete" if self.current.simulation else "none"
                    ),
                ).model_dump(mode="json")
                return self.output

            self.output = _with_event(
                self.current,
                "research_decision",
                "DECISION_MADE",
                decision=ExperimentDecision.NEW_HYPOTHESIS.value,
                reason="STRATEGIST_CHOSE_NEW_HYPOTHESIS",
                economic_diagnosis=self.reflection_decision.economic_diagnosis,
            )
            from brain_research.graph.nodes.persistence_nodes import (
                _should_refresh_packet_for_queue,
            )

            self.output["research_decision"] = ExperimentDecision.NEW_HYPOTHESIS.value
            self.output["research_decision_reason"] = "STRATEGIST_CHOSE_NEW_HYPOTHESIS"
            if not self.current.hypothesis_queue or _should_refresh_packet_for_queue(
                self.current
            ):
                self.output["research_packet"] = None
            self.output["current_hypothesis"] = None
            self.output["hypothesis_card"] = None
            self.output["field_intent_map"] = None
            self.output["data_cartography_contract"] = None
            self.output["selected_prompt_fields"] = []
            self.output["simulation_status"] = None
            self.output["evaluation_status"] = None
            self.output["candidate_batch"] = []
            self.output["candidate_queue"] = []
            self.output["next_candidate_queued"] = False
            self.output["simulation"] = cast(Any, None)
            self.output["evaluation"] = cast(Any, None)
            self.output["submission_request"] = cast(Any, None)
            self.output["candidate"] = cast(Any, None)
            self.output["candidate_id"] = cast(Any, None)
            self.output["iteration_id"] = next_iteration_id(self.current.iteration_id)
            self.output["reflection_directives"] = []
            self.output["diagnostic_culprits"] = []
            self.output["failure_context"] = None
            self.output["status"] = _resolve_status_for_running(self.current)
            return self.output
        return None

    def _resolve_target_candidate(self) -> None:
        """Resolve the candidate the strategist wants refined (or the peak candidate). [5.4 DEEP_REFINE / ORTHOGONAL_PIVOT / EXPLORATION_JUMP / CONTINUE_HYPOTHESIS / MUTATE Target candidate resolution with lineage peak rollback]"""
        assert self.reflection_decision is not None
        self.target_cand: AlphaCandidate | None = None
        self.is_peak_rollback = False
        self._resolve_explicit_target()

        self._find_peak_candidate()

        if self.target_cand is None:
            self.target_cand = self.current.candidate or (
                self.current.parent_candidate
                if isinstance(self.current.parent_candidate, AlphaCandidate)
                else (
                    AlphaCandidate.model_validate(self.current.parent_candidate)
                    if self.current.parent_candidate
                    else None
                )
            )

    def _apply_peak_rollback(self) -> GraphState | None:
        """Enforce adaptive peak-rollback ceilings for peak-candidate rollbacks."""
        from brain_research.config import load_settings

        self.settings = load_settings()
        self.curr_rollback_attempts = dict(
            self.current.peak_candidate_rollback_attempts or {}
        )
        if self.is_peak_rollback and self.target_cand is not None:
            self._compute_rollback_attempts()

            early = self._enforce_rollback_ceiling()
            if early is not None:
                return early
            self.curr_rollback_attempts = self.updated_rollback_attempts
        return None

    def _handle_no_target(self) -> GraphState | None:
        """Fall back to the queue or a new hypothesis when no target exists."""
        if self.target_cand is None:
            if self.current.candidate_queue:
                self.compiler = ExpressionCompiler(
                    self.current.catalog or default_catalog()
                )
                self.valid_queue = [
                    AlphaCandidate.model_validate(q) if isinstance(q, dict) else q
                    for q in self.current.candidate_queue
                    if self.compiler.validate(
                        (
                            AlphaCandidate.model_validate(q)
                            if isinstance(q, dict)
                            else q
                        ).expression
                    ).valid
                ]
                if self.valid_queue:
                    self.next_cand = self.valid_queue[0]
                    self.output = _with_event(
                        self.current,
                        "research_decision",
                        "DECISION_MADE",
                        decision=ExperimentDecision.CONTINUE_HYPOTHESIS.value,
                        reason="EXPLORE_REMAINING_QUEUE_CANDIDATE",
                        candidate_id=self.next_cand.candidate_id,
                    )
                    self.output.update(
                        {
                            "research_decision": ExperimentDecision.CONTINUE_HYPOTHESIS.value,
                            "research_decision_reason": "EXPLORE_REMAINING_QUEUE_CANDIDATE",
                            "candidate": self.next_cand.model_dump(mode="json"),
                            "candidate_id": self.next_cand.candidate_id,
                            "candidate_batch": [],
                            "candidate_queue": [
                                c.model_dump(mode="json")
                                if hasattr(c, "model_dump")
                                else cast(dict[str, Any], c)
                                for c in self.valid_queue[1:]
                            ],
                            "simulation": cast(Any, None),
                            "evaluation": cast(Any, None),
                            "submission_request": cast(Any, None),
                            "next_candidate_queued": True,
                            "iteration_id": next_iteration_id(
                                self.current.iteration_id
                            ),
                            "peak_candidate_rollback_attempts": self.curr_rollback_attempts,
                            "status": _resolve_status_for_running(self.current),
                        }
                    )
                    return self.output

            self.output = _with_event(
                self.current,
                "research_decision",
                "DECISION_MADE",
                decision=ExperimentDecision.NEW_HYPOTHESIS.value,
                reason="NO_TARGET_CANDIDATE_AVAILABLE",
            )
            self.output["research_decision"] = ExperimentDecision.NEW_HYPOTHESIS.value
            self.output["research_decision_reason"] = "NO_TARGET_CANDIDATE_AVAILABLE"
            self.output["candidate_batch"] = []
            self.output["candidate_queue"] = []
            self.output["next_candidate_queued"] = False
            self.output["reflection_directives"] = []
            self.output["diagnostic_culprits"] = []
            self.output["failure_context"] = None
            self.output["status"] = _resolve_status_for_running(self.current)
            return self.output
        return None

    def _check_hypothesis_continuation(self) -> GraphState | None:
        """Pivot to a new hypothesis on sub-threshold continuation. [ADR-156: Anti-Premature Refinement If both current candidate and peak candidate have sub-viable signal (Sharpe < 0.70), do NOT waste LLM tokens and risk non-linear overfitting via premature refinement. Pivot to NEW_HYPOTHESIS instead unless a specific peak candidate is being rolled back.]"""
        self.refl_chosen = getattr(self.reflection_decision, "chosen_decision", None)
        self.active_hyp_id = (
            getattr(self.current.current_hypothesis, "hypothesis_id", "")
            if self.current.current_hypothesis
            else ""
        )
        self.batch_cand_ids = {
            getattr(bc, "candidate_id", None)
            or (bc.get("candidate_id") if isinstance(bc, dict) else None)
            for bc in (self.current.candidate_batch or [])
        }
        self.prior_hyp_exp_count = (
            sum(
                1
                for e in (self.current.experiments or [])
                if (
                    getattr(e, "hypothesis_id", "")
                    or (e.get("hypothesis_id", "") if isinstance(e, dict) else "")
                )
                == self.active_hyp_id
                and (
                    (
                        getattr(getattr(e, "candidate", None), "candidate_id", None)
                        if not isinstance(e, dict)
                        else (e.get("candidate") or {}).get("candidate_id")
                    )
                    not in self.batch_cand_ids
                )
            )
            if self.active_hyp_id
            else 0
        )
        self.has_current_batch_exp = bool(
            self.active_hyp_id
            and any(
                (
                    getattr(e, "hypothesis_id", "")
                    or (e.get("hypothesis_id", "") if isinstance(e, dict) else "")
                )
                == self.active_hyp_id
                for e in (self.current.experiments or [])
            )
        )
        self.hyp_exp_count = self.prior_hyp_exp_count + (
            1 if self.has_current_batch_exp and self.batch_cand_ids else 0
        )
        if not self.batch_cand_ids and self.active_hyp_id:
            self.hyp_exp_count = self.prior_hyp_exp_count
        from brain_research.config import load_settings

        self.settings = getattr(self.current, "settings", None) or load_settings()
        self.min_continuation_attempts = getattr(
            self.settings, "hypothesis_min_continuation_attempts", 2
        )

        if (
            self.refl_chosen
            in (ExperimentDecision.CONTINUE_HYPOTHESIS.value, "CONTINUE_HYPOTHESIS")
            and self.curr_sharpe < 0.70
            and self.peak_sharpe < 0.70
            and not self.is_peak_rollback
            and self.hyp_exp_count >= self.min_continuation_attempts
        ):
            self.reason_str = f"SUB_THRESHOLD_SHARPE_PIVOT_NEW_HYPOTHESIS: peak={self.peak_sharpe:.2f}, curr={self.curr_sharpe:.2f} < 0.70"
            self.output = _with_event(
                self.current,
                "research_decision",
                "DECISION_MADE",
                decision=ExperimentDecision.NEW_HYPOTHESIS.value,
                reason=self.reason_str,
                peak_sharpe=self.peak_sharpe,
                curr_sharpe=self.curr_sharpe,
            )
            self.output["research_decision"] = ExperimentDecision.NEW_HYPOTHESIS.value
            self.output["research_decision_reason"] = self.reason_str
            self.output["candidate_batch"] = []
            self.output["candidate_queue"] = []
            self.output["next_candidate_queued"] = False
            self.output["reflection_directives"] = []
            self.output["diagnostic_culprits"] = []
            self.output["failure_context"] = None
            self.output["allocation_contract"] = {}
            self.output["field_intent_map"] = None
            self.output["selected_prompt_fields"] = []
            self.output["hypothesis_card"] = None
            self.output["candidate"] = None
            self.output["candidate_id"] = None
            self.output["status"] = _resolve_status_for_running(self.current)
            return self.output
        return None

    def _align_target_with_state(self) -> GraphState | None:
        """Align simulation/evaluation with the chosen target candidate. [Cross-hypothesis continuation requires a fresh, fully bound contract. Never partially restore an old hypothesis under the current allocation.]"""
        assert self.target_cand is not None
        self.active_hypothesis = self.current.current_hypothesis
        self.target_hyp_id = (
            getattr(self.target_cand, "hypothesis_id", None)
            if self.target_cand
            else None
        )
        if (
            self.target_hyp_id
            and self.active_hypothesis
            and (self.active_hypothesis.hypothesis_id != self.target_hyp_id)
        ):
            self.output = _with_event(
                self.current,
                "research_decision",
                "TARGET_HYPOTHESIS_MISMATCH",
                target_candidate_id=self.target_cand.candidate_id
                if self.target_cand
                else None,
                target_hypothesis_id=self.target_hyp_id,
            )
            self.output["status"] = "BLOCKED"
            self.output["research_decision_reason"] = "TARGET_HYPOTHESIS_MISMATCH"
            return self.output

        self.target_simulation = self.current.simulation
        self.target_evaluation = self.current.evaluation
        if self.target_cand.candidate_id != getattr(
            self.current.candidate, "candidate_id", None
        ):
            self.target_experiment = next(
                (
                    exp
                    for exp in reversed(self.current.experiments)
                    if exp.candidate
                    and exp.candidate.candidate_id == self.target_cand.candidate_id
                ),
                None,
            )
            self.target_simulation = (
                self.target_experiment.simulation if self.target_experiment else None
            )
            self.target_evaluation = (
                self.target_experiment.evaluation if self.target_experiment else None
            )
        if (
            self.target_simulation
            and self.target_simulation.candidate_id != self.target_cand.candidate_id
        ):
            self.target_simulation = None
        if (
            self.target_evaluation
            and self.target_evaluation.candidate_id != self.target_cand.candidate_id
        ):
            self.target_evaluation = None
        return None

    def _refine_target(self) -> None:
        """Refine the target candidate through the alpha agent. [Invoke Modeler (AlphaRefiner)]"""
        assert self.reflection_decision is not None
        assert self.target_cand is not None
        self.refined_candidates: list[AlphaCandidate] = []
        if _run_budget_expired(self.current):
            logger.info(
                "Run duration budget expired before candidate refinement (limit=%ds); skipping LLM refinement.",
                self.current.policy.limits.max_duration_seconds,
            )
        else:
            if hasattr(self.active_agent, "refine_with_strategic_directive"):
                try:
                    self.refined_candidates = (
                        self.active_agent.refine_with_strategic_directive(
                            decision=self.reflection_decision,
                            target_candidate=self.target_cand,
                            simulation=self.target_simulation,
                            evaluation=self.target_evaluation,
                            failed_checks=self.target_simulation.checks
                            if self.target_simulation
                            else None,
                            rejection_reasons=self.target_evaluation.rejection_reasons
                            if self.target_evaluation
                            else None,
                            hypothesis=self.active_hypothesis,
                            packet=self.current.research_packet,
                            policy=self.current.policy,
                            excluded_expressions=self.current.excluded_expressions,
                            excluded_field_names=self.current.excluded_field_names,
                            reflection_directives=self.current.reflection_directives,
                            diagnostic_culprits=self.current.diagnostic_culprits,
                            quarantined_fields=self.current.quarantined_fields,
                        )
                    )
                    if not isinstance(self.refined_candidates, list) or not all(
                        isinstance(c, AlphaCandidate) for c in self.refined_candidates
                    ):
                        self.refined_candidates = []
                except Exception:
                    self.refined_candidates = []

            if not self.refined_candidates and hasattr(
                self.active_agent, "refine_candidate_with_llm"
            ):
                try:
                    self.refined_candidates = (
                        self.active_agent.refine_candidate_with_llm(
                            candidate=self.target_cand,
                            simulation=self.target_simulation,
                            evaluation=self.target_evaluation,
                            hypothesis=self.active_hypothesis,
                            packet=self.current.research_packet,
                            policy=self.current.policy,
                            excluded_expressions=self.current.excluded_expressions,
                            excluded_field_names=self.current.excluded_field_names,
                            reflection_directives=self.current.reflection_directives,
                            diagnostic_culprits=self.current.diagnostic_culprits,
                            quarantined_fields=self.current.quarantined_fields,
                        )
                    )
                    if not isinstance(self.refined_candidates, list) or not all(
                        isinstance(c, AlphaCandidate) for c in self.refined_candidates
                    ):
                        self.refined_candidates = []
                except Exception:
                    self.refined_candidates = []

    def _promote_winning_candidate(self) -> GraphState | None:
        """Promote the winning candidate or compute optimizer viability inputs. [Check if current evaluated candidate is viable for optimization before consuming queue]"""
        self._compute_optimizer_viability()

        # ADR-185: Absolute Priority for Passed Candidates.
        # If the current candidate or any candidate in recent experiments PASSED all criteria
        # (Sharpe >= 1.25, Fitness >= 1.00, 0 failed checks), PROMOTE IT DIRECTLY!
        # Do NOT mutate, do NOT route to optimizer, and do NOT replace it with an inferior variant.
        self._find_winning_candidate()

        if self.winning_cand is not None:
            self.output = _with_event(
                self.current,
                "research_decision",
                "DECISION_MADE",
                decision=ExperimentDecision.PROMOTE.value,
                reason="CANDIDATE_PASSED_EVALUATION_DIRECT_PROMOTION",
                candidate_id=self.winning_cand.candidate_id,
            )
            self.output.update(
                {
                    "research_decision": ExperimentDecision.PROMOTE.value,
                    "research_decision_reason": "CANDIDATE_PASSED_EVALUATION_DIRECT_PROMOTION",
                    "candidate": self.winning_cand.model_dump(mode="json"),
                    "candidate_id": self.winning_cand.candidate_id,
                    "status": _resolve_status_for_running(self.current),
                }
            )
            if self.winning_sim is not None:
                self.output["simulation"] = (
                    self.winning_sim.model_dump(mode="json")
                    if hasattr(self.winning_sim, "model_dump")
                    else self.winning_sim
                )
            if self.winning_eval is not None:
                self.output["evaluation"] = (
                    self.winning_eval.model_dump(mode="json")
                    if hasattr(self.winning_eval, "model_dump")
                    else self.winning_eval
                )
            return self.output
        return None

    def _motif_budget_check(self) -> GraphState | None:
        """Evaluate motif attempt budget for the optimizer gate."""
        self.cand_expr = (
            self.current.candidate.expression if self.current.candidate else ""
        )
        self.motif_sig = compute_motif_signature(self.cand_expr)
        self.motif_attempts = dict(self.current.motif_attempts or {})
        self.motif_count = (
            self.motif_attempts.get(self.motif_sig, 0) if self.motif_sig else 0
        )

        # ADR-196: Motif Stagnation Circuit Breaker
        # If the same structural motif has been attempted/optimized >= 2 times and candidate did not pass,
        # break the endless mutation/optimizer loop and force NEW_HYPOTHESIS.
        if self.motif_sig and self.motif_count >= 2:
            self.output = _with_event(
                self.current,
                "research_decision",
                "DECISION_MADE",
                decision=ExperimentDecision.NEW_HYPOTHESIS.value,
                reason="MOTIF_STAGNATION_CIRCUIT_BREAKER_TRIGGERED",
                candidate_id=self.current.candidate.candidate_id
                if self.current.candidate
                else None,
            )
            self.output.update(
                {
                    "research_decision": ExperimentDecision.NEW_HYPOTHESIS.value,
                    "research_decision_reason": "MOTIF_STAGNATION_CIRCUIT_BREAKER_TRIGGERED",
                    "candidate": self.current.candidate.model_dump(mode="json")
                    if self.current.candidate
                    else None,
                    "candidate_id": self.current.candidate.candidate_id
                    if self.current.candidate
                    else None,
                    "motif_attempts": self.motif_attempts,
                    "status": _resolve_status_for_running(self.current),
                }
            )
            return self.output
        return None

    def _route_viable_for_optimizer(self) -> GraphState | None:
        """Route a viable candidate to the optimizer with refined candidates preserved."""
        self.is_candidate_viable_for_opt = bool(
            self.current.candidate
            and self.current.evaluation
            and not self.has_candidate_optimized
            and not self.has_subuniverse_failure
            and (
                self.eval_sh >= 1.20
                or self.eval_sh >= self.near_pass_threshold
                or (
                    self.eval_sh >= 1.25
                    and self.eval_fit >= 0.70
                    and self.cand_to <= 0.45
                )
                or (self.cand_pnl >= 1_000_000.0 and self.eval_sh >= 1.00)
                or (
                    self.cand_pnl > 1_000_000.0
                    and self.eval_sh >= self.target_sh * 0.5
                    and self.cand_to <= 0.35
                )
            )
        )

        if self.is_candidate_viable_for_opt:
            self.updated_motif_attempts = dict(self.motif_attempts)
            if self.motif_sig:
                self.updated_motif_attempts[self.motif_sig] = self.motif_count + 1
            self.output = _with_event(
                self.current,
                "research_decision",
                "DECISION_MADE",
                decision=ExperimentDecision.MUTATE_CANDIDATE.value,
                reason="NEAR_PASS_CANDIDATE_ROUTE_TO_OPTIMIZER",
                candidate_id=self.current.candidate.candidate_id
                if self.current.candidate
                else None,
            )
            # ADR-180: Single Source of Truth for Refinement.
            # Preserve 100% of refined_candidates generated by Modeler into candidate_batch/queue
            # so they are inherited by the optimizer rather than thrown away and re-generated.
            self.preserved_batch = (
                [c.model_dump(mode="json") for c in self.refined_candidates]
                if self.refined_candidates
                else []
            )
            # ADR-190: Preserve the evaluated near-pass candidate for optimizer
            # and queue ALL refined_candidates for optimizer inheritance.
            self.preserved_queue = (
                [c.model_dump(mode="json") for c in self.refined_candidates]
                + [
                    c.model_dump(mode="json")
                    if hasattr(c, "model_dump")
                    else cast(dict[str, Any], c)
                    for c in self.current.candidate_queue
                ]
                if self.refined_candidates
                else [
                    c.model_dump(mode="json")
                    if hasattr(c, "model_dump")
                    else cast(dict[str, Any], c)
                    for c in self.current.candidate_queue
                ]
            )
            self.active_target_cand = self.current.candidate
            self.output.update(
                {
                    "research_decision": ExperimentDecision.MUTATE_CANDIDATE.value,
                    "research_decision_reason": "NEAR_PASS_CANDIDATE_ROUTE_TO_OPTIMIZER",
                    "candidate": self.active_target_cand.model_dump(mode="json")
                    if self.active_target_cand
                    else None,
                    "candidate_id": self.active_target_cand.candidate_id
                    if self.active_target_cand
                    else None,
                    "candidate_batch": self.preserved_batch,
                    "candidate_queue": self.preserved_queue,
                    "submission_request": cast(Any, None),
                    "next_candidate_queued": False,
                    "motif_attempts": self.updated_motif_attempts,
                    "status": _resolve_status_for_running(self.current),
                }
            )
            return self.output
        return None

    def _handle_directional_pivot(self) -> GraphState | None:
        """Emit the pivot decision for ORTHOGONAL_PIVOT / REMAP_FIELDS style choices."""
        assert self.reflection_decision is not None
        self.refl_chosen = getattr(self.reflection_decision, "chosen_decision", None)
        self.refl_chosen_val = (
            self.refl_chosen.value
            if self.refl_chosen is not None and hasattr(self.refl_chosen, "value")
            else str(self.refl_chosen or "")
        ).upper()
        self.is_directional_pivot = self.refl_chosen_val in (
            "ORTHOGONAL_PIVOT",
            "REMAP_FIELDS",
            "NEW_HYPOTHESIS",
            "ABANDON",
        )

        # If strategist explicitly chose a directional pivot, do not resurrect failed candidates from stale queue (ADR-209)
        if self.is_directional_pivot and not self.refined_candidates:
            self.reason_str = f"STRATEGIST_CHOSE_{self.refl_chosen_val}"
            self.decision_target = (
                "REMAP_FIELDS"
                if self.refl_chosen_val == "REMAP_FIELDS"
                else (
                    "ORTHOGONAL_PIVOT"
                    if self.refl_chosen_val == "ORTHOGONAL_PIVOT"
                    else (
                        ExperimentDecision.NEW_HYPOTHESIS.value
                        if self.refl_chosen_val == "NEW_HYPOTHESIS"
                        else ExperimentDecision.ABANDON.value
                    )
                )
            )
            self.output = _with_event(
                self.current,
                "research_decision",
                "DECISION_MADE",
                decision=self.decision_target,
                reason=self.reason_str,
                economic_diagnosis=self.reflection_decision.economic_diagnosis,
            )
            self.output.update(
                {
                    "research_decision": self.decision_target,
                    "research_decision_reason": self.reason_str,
                    "candidate_batch": [],
                    "candidate_queue": [],
                    "next_candidate_queued": False,
                    "status": _resolve_status_for_running(self.current),
                }
            )
            return self.output
        return None

    def _consume_queue_after_refine(self) -> GraphState | None:
        """Consume the queue when refinement produced no candidates. [If candidate_queue has remaining items and refinement produced no new candidates, consume queue]"""
        if (
            not self.is_directional_pivot
            and not self.refined_candidates
            and self.current.candidate_queue
        ):
            self.compiler = ExpressionCompiler(
                self.current.catalog or default_catalog()
            )
            self.valid_queue = [
                AlphaCandidate.model_validate(q) if isinstance(q, dict) else q
                for q in self.current.candidate_queue
                if self.compiler.validate(
                    (
                        AlphaCandidate.model_validate(q) if isinstance(q, dict) else q
                    ).expression
                ).valid
            ]
            if self.valid_queue:
                self.next_cand = self.valid_queue[0]
                self.output = _with_event(
                    self.current,
                    "research_decision",
                    "DECISION_MADE",
                    decision=ExperimentDecision.CONTINUE_HYPOTHESIS.value,
                    reason="EXPLORE_REMAINING_QUEUE_CANDIDATE",
                    candidate_id=self.next_cand.candidate_id,
                )
                self.output.update(
                    {
                        "research_decision": ExperimentDecision.CONTINUE_HYPOTHESIS.value,
                        "research_decision_reason": "EXPLORE_REMAINING_QUEUE_CANDIDATE",
                        "candidate": self.next_cand.model_dump(mode="json"),
                        "candidate_id": self.next_cand.candidate_id,
                        "candidate_batch": [],
                        "candidate_queue": [
                            c.model_dump(mode="json")
                            if hasattr(c, "model_dump")
                            else cast(dict[str, Any], c)
                            for c in self.valid_queue[1:]
                        ],
                        "simulation": cast(Any, None),
                        "evaluation": cast(Any, None),
                        "submission_request": cast(Any, None),
                        "next_candidate_queued": True,
                        "iteration_id": next_iteration_id(self.current.iteration_id),
                        "peak_candidate_rollback_attempts": self.curr_rollback_attempts,
                        "status": _resolve_status_for_running(self.current),
                    }
                )
                return self.output
        return None

    def _emit_refined_candidates(self) -> GraphState | None:
        """Emit refined candidates as the MUTATE_CANDIDATE decision."""
        assert self.reflection_decision is not None
        assert self.target_cand is not None
        if self.refined_candidates:
            self.primary_candidate = self.refined_candidates[0]
            self.rest_candidates = self.refined_candidates[1:]
            self.output = _with_event(
                self.current,
                "research_decision",
                "DECISION_MADE",
                decision=ExperimentDecision.MUTATE_CANDIDATE.value,
                reason="LLM_REFINED_CORE_EXPRESSION",
                original_candidate_id=self.target_cand.candidate_id,
                remediation_count=len(self.refined_candidates),
                economic_diagnosis=self.reflection_decision.economic_diagnosis,
                chosen_decision=(
                    self.reflection_decision.chosen_decision.value
                    if hasattr(self.reflection_decision.chosen_decision, "value")
                    else str(self.reflection_decision.chosen_decision)
                ),
            )

            self._apply_refined_payload()
            return self.output
        return None

    def _emit_no_candidates(self) -> GraphState:
        """Emit NEW_HYPOTHESIS when refinement produced nothing."""
        self.output = _with_event(
            self.current,
            "research_decision",
            "DECISION_MADE",
            decision=ExperimentDecision.NEW_HYPOTHESIS.value,
            reason="REFINEMENT_PRODUCED_NO_CANDIDATES",
        )
        self.output["research_decision"] = ExperimentDecision.NEW_HYPOTHESIS.value
        self.output["research_decision_reason"] = "REFINEMENT_PRODUCED_NO_CANDIDATES"
        self.output["candidate_batch"] = []
        self.output["candidate_queue"] = []
        self.output["next_candidate_queued"] = False
        self.output["simulation"] = cast(Any, None)
        self.output["evaluation"] = cast(Any, None)
        self.output["submission_request"] = cast(Any, None)
        self.output["iteration_id"] = next_iteration_id(self.current.iteration_id)
        self.output["reflection_directives"] = []
        self.output["diagnostic_culprits"] = []
        self.output["failure_context"] = None
        self.output["status"] = _resolve_status_for_running(self.current)
        return self.output

    def _apply_refined_payload(self) -> None:
        """Write the MUTATE_CANDIDATE payload for the refined candidates."""
        assert self.target_cand is not None
        self.output.update(
            {
                "research_decision": ExperimentDecision.MUTATE_CANDIDATE.value,
                "research_decision_reason": "LLM_REFINED_CORE_EXPRESSION",
                "candidate": self.primary_candidate.model_dump(mode="json"),
                "candidate_id": self.primary_candidate.candidate_id,
                "candidate_batch": [
                    c.model_dump(mode="json") for c in self.refined_candidates
                ],
                "candidate_queue": (
                    lambda: [
                        *[
                            c.model_dump(mode="json")
                            if hasattr(c, "model_dump")
                            else cast(dict[str, Any], c)
                            for c in self.rest_candidates
                        ],
                        *(
                            []
                            if self.is_directional_pivot
                            else [
                                (
                                    c.model_dump(mode="json")
                                    if hasattr(c, "model_dump")
                                    else cast(dict[str, Any], c)
                                )
                                for c in self.current.candidate_queue
                                if (
                                    c.candidate_id
                                    if isinstance(c, AlphaCandidate)
                                    else (
                                        c.get("candidate_id")
                                        if isinstance(c, dict)
                                        else None
                                    )
                                )
                                not in {
                                    disp.candidate_id
                                    for disp in getattr(
                                        self.reflection_decision,
                                        "batch_dispositions",
                                        [],
                                    )
                                    if getattr(disp, "disposition", "") == "DISCARD"
                                }
                                and (
                                    self.active_hypothesis is None
                                    or (
                                        c.hypothesis_id
                                        if isinstance(c, AlphaCandidate)
                                        else (
                                            c.get("hypothesis_id")
                                            if isinstance(c, dict)
                                            else None
                                        )
                                    )
                                    == getattr(
                                        self.active_hypothesis,
                                        "hypothesis_id",
                                        None,
                                    )
                                )
                            ]
                        ),
                    ]
                )(),
                "current_hypothesis": (
                    self.active_hypothesis.model_dump(mode="json")
                    if isinstance(self.active_hypothesis, ResearchHypothesis)
                    else (
                        self.active_hypothesis
                        if isinstance(self.active_hypothesis, dict)
                        else None
                    )
                ),
                "simulation": None,
                "evaluation": None,
                "optimization_report": None,
                "robustness_report": None,
                "submission_request": cast(Any, None),
                "parent_candidate": (
                    self.target_cand.model_dump(mode="json")
                    if hasattr(self.target_cand, "model_dump")
                    else cast(dict[str, Any] | None, self.target_cand)
                ),
                "next_candidate_queued": True,
                "status": _resolve_status_for_running(self.current),
                "workflow_mode": "exploitation",
                "consecutive_jump_failures": 0,
                "iteration_id": next_iteration_id(self.current.iteration_id),
                "peak_candidate_rollback_attempts": self.curr_rollback_attempts,
            }
        )

    def _compute_optimizer_viability(self) -> None:
        """Compute metric/optimizer state used to decide optimizer routing."""
        self.sim_m = self.current.simulation.metrics if self.current.simulation else {}
        self.eval_sh = float(
            (self.current.evaluation.scorecard if self.current.evaluation else {}).get(
                "sharpe", self.sim_m.get("sharpe", 0.0)
            )
            or 0.0
        )
        self.eval_fit = float(
            (self.current.evaluation.scorecard if self.current.evaluation else {}).get(
                "fitness", self.sim_m.get("fitness", 0.0)
            )
            or 0.0
        )
        self.cand_pnl = float(self.sim_m.get("pnl", 0.0) or 0.0)
        self.cand_to = float(self.sim_m.get("turnover", 1.0) or 1.0)
        self.target_sh = resolve_policy_thresholds(
            self.current.evaluation_policy
        ).min_sharpe
        self.near_pass_threshold = self.target_sh * 0.95

        self.curr_cid = (
            getattr(self.current.candidate, "candidate_id", None)
            if self.current.candidate
            else None
        )
        self.opt_rep = self.state.get("optimization_report")
        self.has_candidate_optimized = bool(
            (
                isinstance(self.opt_rep, dict)
                and self.opt_rep.get("candidate_id") == self.curr_cid
            )
            or (
                self.current.candidate is not None
                and getattr(self.current.candidate, "is_optimized", False)
            )
        )

        self.has_subuniverse_failure = bool(
            self.current.evaluation
            and any(
                "SUB_UNIVERSE" in str(r).upper()
                for r in (self.current.evaluation.rejection_reasons or [])
            )
        )

    def _find_winning_candidate(self) -> None:
        """Locate the passed candidate that should be promoted, if any."""
        self.winning_cand: AlphaCandidate | None = None
        self.winning_sim: Any = None
        self.winning_eval: Any = None
        if (
            self.current.candidate
            and self.current.evaluation
            and self.current.evaluation.passed
        ):
            self.winning_cand = self.current.candidate
            self.winning_sim = self.current.simulation
            self.winning_eval = self.current.evaluation
        else:
            for exp in reversed(self.current.experiments or []):
                if (
                    exp.candidate
                    and exp.evaluation
                    and getattr(exp.evaluation, "passed", False)
                ):
                    self.winning_cand = exp.candidate
                    self.winning_sim = exp.simulation
                    self.winning_eval = exp.evaluation
                    break

    def _compute_rollback_attempts(self) -> None:
        """Compute rollback key, attempts and adaptive ceiling for the peak candidate."""
        assert self.target_cand is not None
        self.peak_cand_id = self.target_cand.candidate_id
        self.target_exp = None
        for exp in self.current.experiments:
            if (
                exp.candidate
                and exp.candidate.candidate_id == self.target_cand.candidate_id
            ):
                self.target_exp = exp
                break
        if (
            self.target_exp is None
            and self.peak_exp
            and self.peak_exp.candidate
            and self.peak_exp.candidate.candidate_id == self.target_cand.candidate_id
        ):
            self.target_exp = self.peak_exp

        self.adaptive_ceiling = compute_adaptive_rollback_ceiling(
            self.target_exp or self.peak_exp, self.settings
        )

        # Rollback key resolution: hypothesis_id if present, else AST structural fingerprint
        self.rollback_key: str
        if (
            self.current.current_hypothesis
            and self.current.current_hypothesis.hypothesis_id
        ):
            self.rollback_key = self.current.current_hypothesis.hypothesis_id
        elif self.target_cand and getattr(self.target_cand, "hypothesis_id", None):
            self.rollback_key = str(
                self.target_cand.hypothesis_id or self.target_cand.candidate_id
            )
        elif self.target_cand and getattr(self.target_cand, "expression", None):
            try:
                from brain_research.application.context_compiler import (
                    extract_signal_structural_fingerprint,
                )

                self.fp = extract_signal_structural_fingerprint(
                    self.target_cand.expression
                )
                self.rollback_key = self.fp or self.target_cand.candidate_id
            except Exception:
                self.rollback_key = self.target_cand.candidate_id
        else:
            self.rollback_key = (
                self.target_cand.candidate_id if self.target_cand else "unknown"
            )

        self.attempts = max(
            self.curr_rollback_attempts.get(self.rollback_key, 0),
            self.curr_rollback_attempts.get(self.peak_cand_id, 0),
        )
        self.updated_rollback_attempts = {
            **self.curr_rollback_attempts,
            self.rollback_key: self.attempts + 1,
        }
        if self.peak_cand_id != self.rollback_key:
            self.updated_rollback_attempts[self.peak_cand_id] = self.attempts + 1

    def _enforce_rollback_ceiling(self) -> GraphState | None:
        """Pivot to a new hypothesis when the rollback ceiling is reached."""
        if self.attempts >= self.adaptive_ceiling:
            self.reason_str = f"ADAPTIVE_PEAK_ROLLBACK_CIRCUIT_BREAKER_TRIGGERED: ceiling={self.adaptive_ceiling}"
            self.output = _with_event(
                self.current,
                "research_decision",
                "DECISION_MADE",
                decision=ExperimentDecision.NEW_HYPOTHESIS.value,
                reason=self.reason_str,
                peak_candidate_id=self.peak_cand_id,
                attempts=self.attempts,
                ceiling=self.adaptive_ceiling,
            )
            self.output.update(
                {
                    "research_decision": ExperimentDecision.NEW_HYPOTHESIS.value,
                    "research_decision_reason": self.reason_str,
                    "candidate_batch": [],
                    "candidate_queue": [],
                    "next_candidate_queued": False,
                    "simulation": cast(Any, None),
                    "evaluation": cast(Any, None),
                    "submission_request": cast(Any, None),
                    "candidate": cast(Any, None),
                    "candidate_id": cast(Any, None),
                    "iteration_id": next_iteration_id(self.current.iteration_id),
                    "peak_candidate_rollback_attempts": self.updated_rollback_attempts,
                    "reflection_directives": [],
                    "diagnostic_culprits": [],
                    "failure_context": None,
                    "status": _resolve_status_for_running(self.current),
                }
            )
            return self.output
        return None

    def _resolve_explicit_target(self) -> None:
        """Resolve the strategist-named target candidate from batch/experiments."""
        assert self.reflection_decision is not None
        if self.reflection_decision.target_candidate_id:
            # Check current batch candidates first
            if self.current.candidate_batch:
                for bc in self.current.candidate_batch:
                    if bc.candidate_id == self.reflection_decision.target_candidate_id:
                        self.target_cand = bc
                        break
            if self.target_cand is None:
                for exp in self.current.experiments:
                    if (
                        exp.candidate
                        and exp.candidate.candidate_id
                        == self.reflection_decision.target_candidate_id
                    ):
                        self.target_cand = exp.candidate
                        if (
                            self.current.candidate
                            and self.target_cand.candidate_id
                            != self.current.candidate.candidate_id
                        ):
                            self.is_peak_rollback = True
                        break
            if self.target_cand is None:
                if (
                    self.current.candidate
                    and self.current.candidate.candidate_id
                    == self.reflection_decision.target_candidate_id
                ):
                    self.target_cand = self.current.candidate
                elif (
                    self.current.parent_candidate
                    and getattr(self.current.parent_candidate, "candidate_id", None)
                    == self.reflection_decision.target_candidate_id
                ):
                    self.target_cand = (
                        self.current.parent_candidate
                        if isinstance(self.current.parent_candidate, AlphaCandidate)
                        else AlphaCandidate.model_validate(
                            self.current.parent_candidate
                        )
                    )
                    if (
                        self.current.candidate
                        and self.target_cand
                        and self.target_cand.candidate_id
                        != self.current.candidate.candidate_id
                    ):
                        self.is_peak_rollback = True

    def _find_peak_candidate(self) -> None:
        """Find the best earlier candidate of the active hypothesis for peak rollback."""
        self.peak_exp = None
        self.peak_sharpe = -999.0
        self.curr_hyp_id_for_peak = (
            getattr(self.current.current_hypothesis, "hypothesis_id", None)
            if self.current.current_hypothesis
            else None
        )
        for exp in self.current.experiments:
            if exp.candidate:
                self.exp_hid = getattr(exp.candidate, "hypothesis_id", None) or getattr(
                    exp, "hypothesis_id", None
                )
                if self.exp_hid == "default-hypothesis":
                    self.exp_hid = None
                if (
                    self.curr_hyp_id_for_peak
                    and self.exp_hid
                    and str(self.exp_hid) != str(self.curr_hyp_id_for_peak)
                ):
                    continue
                self.s = float((exp.metrics or {}).get("sharpe", -999.0) or -999.0)
                if self.s > self.peak_sharpe:
                    self.peak_sharpe = self.s
                    self.peak_exp = exp
        self.curr_sharpe = float(
            (self.current.simulation.metrics if self.current.simulation else {}).get(
                "sharpe", -999.0
            )
            or -999.0
        )
        if (
            self.peak_exp
            and self.peak_exp.candidate
            and self.peak_sharpe >= 0.80
            and self.peak_sharpe > self.curr_sharpe + 0.4
        ):
            if self.target_cand is None or (
                self.current.candidate
                and self.target_cand.candidate_id == self.current.candidate.candidate_id
            ):
                self.target_cand = self.peak_exp.candidate
                self.is_peak_rollback = True

    def _select_promote_targets(self) -> None:
        """Select the primary and extra candidates to promote."""
        assert self.reflection_decision is not None
        self.all_dispositions = list(
            getattr(self.reflection_decision, "batch_dispositions", [])
        )
        self.promoted_from_dispositions = [
            disp.candidate_id
            for disp in self.all_dispositions
            if getattr(disp, "disposition", "") == "PROMOTE"
            or getattr(disp, "disposition", "") == StrategicDecisionType.PROMOTE.value
        ]
        self.valid_dispositions = [
            cid
            for cid in self.promoted_from_dispositions
            if _is_valid_promote_target(self.current, cid)
        ]
        self.primary_promote_id: str | None = None
        if self.chosen == StrategicDecisionType.PROMOTE:
            self.target_id = self.reflection_decision.target_candidate_id
            if _is_valid_promote_target(self.current, self.target_id):
                self.primary_promote_id = self.target_id
            elif self.current.candidate is not None and _is_valid_promote_target(
                self.current, self.current.candidate.candidate_id
            ):
                self.primary_promote_id = self.current.candidate.candidate_id
        if self.primary_promote_id is None and self.valid_dispositions:
            self.primary_promote_id = self.valid_dispositions[0]
        self.is_promote_chosen = self.primary_promote_id is not None
        if not self.is_promote_chosen and (
            self.chosen == StrategicDecisionType.PROMOTE
            or self.promoted_from_dispositions
        ):
            self.reflection_decision = self.reflection_decision.model_copy(
                update={
                    "chosen_decision": StrategicDecisionType.DEEP_REFINE
                    if self.chosen == StrategicDecisionType.PROMOTE
                    else self.chosen,
                    "batch_dispositions": [
                        d
                        for d in self.all_dispositions
                        if d.candidate_id not in self.promoted_from_dispositions
                    ],
                }
            )
            self.chosen = self.reflection_decision.chosen_decision
        self.promoted_from_dispositions = self.valid_dispositions

    def _emit_promote_decision(self) -> GraphState | None:
        """Emit the PROMOTE decision with the promoted experiments."""
        assert self.reflection_decision is not None
        if self.is_promote_chosen:
            self.primary_promote_cand: AlphaCandidate | None = None
            self.primary_exp: CandidateExperiment | None = None
            self.current_is_primary = (
                self.current.candidate is not None
                and self.current.candidate.candidate_id == self.primary_promote_id
            )
            if self.current_is_primary and (
                self.current.evaluation is not None
                and self.current.evaluation.passed
                and evaluation_belongs_to_candidate(self.current)
            ):
                self.primary_promote_cand = self.current.candidate
            else:
                self.primary_exp = _promote_experiment(
                    self.current, self.primary_promote_id
                )
                if self.primary_exp is not None:
                    self.primary_promote_cand = self.primary_exp.candidate
                    for bc in self.current.candidate_batch:
                        if bc.candidate_id == self.primary_promote_id:
                            self.primary_promote_cand = bc
                            break

            # Only valid (passed) extra promoted candidates are queued for later promotion
            self.extra_promoted_cands = []
            if self.current.candidate_batch:
                for bc in self.current.candidate_batch:
                    if bc.candidate_id in self.promoted_from_dispositions and (
                        self.primary_promote_cand is None
                        or bc.candidate_id != self.primary_promote_cand.candidate_id
                    ):
                        self.extra_promoted_cands.append(bc)

            self.output = _with_event(
                self.current,
                "research_decision",
                "DECISION_MADE",
                decision=ExperimentDecision.PROMOTE.value,
                reason="STRATEGIST_CHOSE_PROMOTE",
                economic_diagnosis=self.reflection_decision.economic_diagnosis,
            )
            self.output["research_decision"] = ExperimentDecision.PROMOTE.value
            self.output["research_decision_reason"] = "STRATEGIST_CHOSE_PROMOTE"
            if self.primary_promote_cand:
                self.output["candidate"] = self.primary_promote_cand.model_dump(
                    mode="json"
                )
                self.output["candidate_id"] = self.primary_promote_cand.candidate_id
            if self.primary_exp is not None:
                # The evaluation must belong to the promoted candidate.
                self.output["simulation"] = (
                    self.primary_exp.simulation.model_dump(mode="json")
                    if self.primary_exp.simulation is not None
                    else cast(Any, None)
                )
                self.output["evaluation"] = (
                    self.primary_exp.evaluation.model_dump(mode="json")
                    if self.primary_exp.evaluation is not None
                    else cast(Any, None)
                )
                self.output["current_experiment"] = self.primary_exp.model_dump(
                    mode="json"
                )
            if self.extra_promoted_cands:
                self.output["candidate_queue"] = [
                    *[c.model_dump(mode="json") for c in self.extra_promoted_cands],
                    *[
                        c.model_dump(mode="json")
                        if hasattr(c, "model_dump")
                        else cast(dict[str, Any], c)
                        for c in self.current.candidate_queue
                    ],
                ]
            self.output["next_candidate_queued"] = False
            self.output["status"] = _resolve_status_for_running(self.current)
            self.output["workflow_mode"] = "exploitation"
            if self.primary_promote_cand:
                self.output["parent_candidate"] = self.primary_promote_cand.model_dump(
                    mode="json"
                )
            return self.output
        return None

    def _plan_with_injected_planner(self) -> None:
        """Ask the injected planner for the next experiment plan."""
        assert self.planner is not None
        assert self.current.current_hypothesis is not None
        self.jump_intent_map = self.current.field_intent_map
        if self.current.hypothesis_card is not None:
            self.jump_intent_map = FieldIntentMapper(
                self.current.catalog or default_catalog(),
                mode=pipeline_mode_for_run(
                    self.current.run_id, self.current.pipeline_v2_mode
                ).value,
            ).map(
                self.current.hypothesis_card,
                excluded_field_names=self.current.excluded_field_names,
            )
        self.plan = self.planner.plan_next_experiment(
            hypothesis=self.current.current_hypothesis,
            prior_experiments=self.current.experiments,
            findings=self.current.findings,
            decision=ExperimentDecision.EXPLORATION_JUMP,
            base_expression=self.current.candidate.expression
            if self.current.candidate
            else None,
            canonical_hypothesis_card=self.current.hypothesis_card,
            field_intent_map=self.jump_intent_map,
            prior_experiment_ids=[
                experiment.experiment_id for experiment in self.current.experiments
            ],
            prior_fingerprints=[
                experiment.candidate.fingerprint
                for experiment in self.current.experiments
                if experiment.candidate
            ],
        )
        if self.current.allocation_contract and self.plan:
            self.plan = self.plan.model_copy(
                update={
                    "parameters": {
                        **self.plan.parameters,
                        "allocation_contract": self.current.allocation_contract,
                    }
                }
            )

    def _compile_injected_plan(self) -> GraphState | None:
        """Compile the injected plan's expression into the next candidate."""
        assert self.current.current_hypothesis is not None
        if self.plan and self.plan.proposed_expression:
            self.compiler = ExpressionCompiler(
                self.current.catalog or default_catalog()
            )
            self.val = self.compiler.validate(self.plan.proposed_expression)
            if self.val.valid:
                self.compiled = self.compiler.compile(
                    candidate_id=safe_candidate_id(
                        base_id=self.current.candidate.candidate_id
                        if self.current.candidate
                        else "plan",
                        action=self.plan.experiment_type.value.lower()[:4],
                        extra=self.plan.plan_id,
                    ),
                    expression=self.val.normalized_expression,
                    lineage=[
                        *(
                            getattr(self.current.candidate, "lineage", [])
                            if self.current.candidate
                            else []
                        ),
                        *(
                            [self.current.candidate.candidate_id]
                            if self.current.candidate
                            else []
                        ),
                        f"plan_{self.plan.experiment_type.value.lower()}",
                    ],
                    hypothesis_id=self.current.current_hypothesis.hypothesis_id,
                    version=(
                        getattr(self.current.candidate, "version", 1) + 1
                        if self.current.candidate
                        else 1
                    ),
                )
                self.compiled = self.compiled.model_copy(
                    update={"plan_id": self.plan.plan_id}
                )
                if (
                    self.plan.experiment_type != ExperimentType.EXPLORATION_JUMP
                    and _candidate_is_noop_for_current_request(
                        self.current, self.compiled
                    )
                ):
                    self.output = _with_event(
                        self.current,
                        "research_decision",
                        "CANDIDATE_REJECTED",
                        decision=ExperimentDecision.NEW_HYPOTHESIS.value,
                        reason="NOOP_SIMULATION_REQUEST",
                        plan_id=self.plan.plan_id,
                    )
                    self.output.update(
                        {
                            "research_decision": ExperimentDecision.NEW_HYPOTHESIS.value,
                            "research_decision_reason": "NOOP_SIMULATION_REQUEST",
                            "candidate_batch": [],
                            "candidate_queue": [],
                            "next_candidate_queued": False,
                            "reflection_directives": [],
                            "diagnostic_culprits": [],
                            "failure_context": None,
                            "status": _resolve_status_for_running(self.current),
                        }
                    )
                    return self.output

                self.output = _with_event(
                    self.current,
                    "research_decision",
                    "DECISION_MADE",
                    decision=self.plan.experiment_type.value,
                    reason="PLANNER_PROPOSED_EXPERIMENT",
                    plan_id=self.plan.plan_id,
                )
                self.output.update(
                    {
                        "research_decision": self.plan.experiment_type.value,
                        "research_decision_reason": "PLANNER_PROPOSED_EXPERIMENT",
                        "experiment_plan": self.plan.model_dump(mode="json"),
                        "field_intent_map": (
                            self.jump_intent_map.model_dump(mode="json")
                            if self.jump_intent_map is not None
                            else cast(Any, None)
                        ),
                        "allocation_contract": self.current.allocation_contract,
                        "candidate": self.compiled.model_dump(mode="json"),
                        "candidate_id": self.compiled.candidate_id,
                        "candidate_batch": [self.compiled.model_dump(mode="json")],
                        "candidate_queue": [
                            c.model_dump(mode="json")
                            if hasattr(c, "model_dump")
                            else cast(dict[str, Any], c)
                            for c in self.current.candidate_queue
                        ],
                        "simulation": cast(Any, None),
                        "evaluation": cast(Any, None),
                        "submission_request": cast(Any, None),
                        "next_candidate_queued": True,
                        "iteration_id": next_iteration_id(self.current.iteration_id),
                        "peak_candidate_rollback_attempts": dict(
                            self.current.peak_candidate_rollback_attempts or {}
                        ),
                        "status": _resolve_status_for_running(self.current),
                    }
                )
                return self.output
        return None


def _inner_research_decision_impl(
    state: GraphState,
    alpha_agent: AlphaAgent | None = None,
    planner: ExperimentPlanner | None = None,
) -> GraphState:
    """Pure execution harness coordinating dual-agent cognitive alpha evolution loop."""
    return _ResearchDecisionStage(alpha_agent, planner).run(state)


def _research_decision_impl(
    state: GraphState,
    alpha_agent: AlphaAgent | None = None,
    planner: ExperimentPlanner | None = None,
) -> GraphState:
    """Public decision entrypoint wrapping inner decision logic with quarantine defense."""
    current = GraphStateModel.from_state(state)
    eval_reasons = current.evaluation.rejection_reasons if current.evaluation else []
    failed_checks_list = [
        str(chk.get("name", "")).upper()
        for chk in (
            current.simulation.checks
            if current.simulation and current.simulation.checks
            else []
        )
        if chk.get("result") == "FAIL"
    ]
    eval_metrics_map = current.simulation.metrics if current.simulation else {}
    cand_pnl_val = float(eval_metrics_map.get("pnl", 0.0) or 0.0)
    cand_sharpe_val = (
        float(eval_metrics_map.get("sharpe", 0.0) or 0.0) if current.simulation else 0.0
    )

    new_quarantined_fields: list[str] = []
    if (
        is_quarantine_trigger_failure(
            eval_reasons, failed_checks_list, pnl=cand_pnl_val, sharpe=cand_sharpe_val
        )
        and current.candidate
    ):
        culprits = extract_quarantine_culprits(
            expression=current.candidate.expression,
            fault_culprit=(
                current.diagnostic_report.fault_culprit
                if current.diagnostic_report
                else None
            ),
            reasons=eval_reasons,
            failed_checks=failed_checks_list,
            catalog=current.catalog or default_catalog(),
        )
        if culprits:
            existing = list(current.quarantined_fields or [])
            new_quarantined_fields = [c for c in culprits if c not in existing]
            if new_quarantined_fields:
                current = current.model_copy(
                    update={"quarantined_fields": existing + new_quarantined_fields}
                )
                state = current.to_state()

    output = _inner_research_decision_impl(
        state, alpha_agent=alpha_agent, planner=planner
    )

    current_quarantine = list(current.quarantined_fields or [])
    if "quarantined_fields" in output and isinstance(
        output["quarantined_fields"], list
    ):
        output["quarantined_fields"] = list(
            dict.fromkeys(current_quarantine + output["quarantined_fields"])
        )
    else:
        output["quarantined_fields"] = current_quarantine

    if new_quarantined_fields:
        existing_events = list(output.get("audit_events", []) or [])
        for q_field in new_quarantined_fields:
            q_state = _with_event(
                current,
                "research_decision",
                "FIELD_QUARANTINED",
                quarantined_field=q_field,
                reason="CONCENTRATED_WEIGHT_OR_SPARSITY",
            )
            for ev in q_state.get("audit_events", []):
                ev_type = (
                    ev.get("event_type")
                    if isinstance(ev, dict)
                    else getattr(ev, "event_type", None)
                )
                if ev_type == "FIELD_QUARANTINED" and ev not in existing_events:
                    existing_events.append(ev)
        output["audit_events"] = existing_events

    if output.get("research_decision") == ExperimentDecision.NEW_HYPOTHESIS.value:
        output["reflection_directives"] = []
        output["diagnostic_culprits"] = []
        output["failure_context"] = None
        # ADR-156 / ADR-166: Purge stale hypothesis contracts, queues, and robustness reports
        output["allocation_contract"] = {}
        output["field_intent_map"] = None
        output["selected_prompt_fields"] = []
        output["hypothesis_card"] = None
        output["candidate_queue"] = []
        output["candidate"] = None
        output["candidate_id"] = None
        output["robustness_report"] = None

    return output


def _research_decision(
    state: GraphState,
    alpha_agent: AlphaAgent | None = None,
    planner: ExperimentPlanner | None = None,
) -> GraphState:
    output = _research_decision_impl(state, alpha_agent=alpha_agent, planner=planner)
    current_input = GraphStateModel.from_state(state)
    parent_cand = state.get("parent_candidate") or (
        current_input.candidate.model_dump(mode="json")
        if current_input.candidate
        else None
    )
    eval_metrics_map = (
        current_input.simulation.metrics if current_input.simulation else {}
    )
    cand_pnl_val = float(eval_metrics_map.get("pnl", 0.0) or 0.0)
    cand_turnover_val = float(eval_metrics_map.get("turnover", 1.0) or 1.0)
    eval_reasons = (
        current_input.evaluation.rejection_reasons if current_input.evaluation else []
    )
    failed_checks_list = [
        str(chk.get("name", "")).upper()
        for chk in (
            current_input.simulation.checks
            if current_input.simulation and current_input.simulation.checks
            else []
        )
        if chk.get("result") == "FAIL"
    ]
    has_conc = any(
        term in str(r).upper()
        for r in (eval_reasons + failed_checks_list)
        for term in ("CONCENTRATED_WEIGHT", "WEIGHT_CONCENTRATION", "SUB_UNIVERSE")
    )
    is_high_pnl_or_low_turnover = (
        cand_pnl_val > 200000.0
        or (cand_turnover_val < 0.10 and cand_turnover_val > 0.0)
        or has_conc
    )
    if (
        is_high_pnl_or_low_turnover
        and parent_cand
        and isinstance(output, dict)
        and "parent_candidate" not in output
    ):
        output["parent_candidate"] = parent_cand

    merged = GraphStateModel.from_state(cast(GraphState, {**state, **output}))
    if merged.simulation_settings and isinstance(output, dict):
        output["simulation_settings"] = merged.simulation_settings
    if (
        merged.parent_candidate
        and isinstance(output, dict)
        and "parent_candidate" not in output
    ):
        output["parent_candidate"] = (
            merged.parent_candidate.model_dump(mode="json")
            if hasattr(merged.parent_candidate, "model_dump")
            else merged.parent_candidate
        )
    input_status_val = (
        current_input.status.value
        if hasattr(current_input.status, "value")
        else str(current_input.status)
    )
    if input_status_val in TERMINAL_STATUSES and isinstance(output, dict):
        output["status"] = input_status_val
    if (
        isinstance(output, dict)
        and output.get("research_decision") == ExperimentDecision.NEW_HYPOTHESIS.value
    ):
        from brain_research.graph.nodes.persistence_nodes import (
            _should_refresh_packet_for_queue,
        )

        # Every fresh-direction branch shares the same attempt boundary. Keep
        # durable experiments/findings, but never reuse their operational state.
        if not current_input.hypothesis_queue or _should_refresh_packet_for_queue(
            current_input
        ):
            output["research_packet"] = None
        output["current_hypothesis"] = None
        output["data_cartography_contract"] = None
        output["simulation"] = None
        output["simulation_status"] = None
        output["evaluation"] = None
        output["evaluation_status"] = None
        output["submission"] = None
        output["submission_request"] = None
        output["screening_simulation"] = None
        output["screening_evaluation"] = None
        output["candidate_batch"] = []
        output["parent_candidate"] = None
        output["terminal_summary"] = None
        output["iteration_id"] = next_iteration_id(current_input.iteration_id)
        output["reflection_directives"] = []
        output["diagnostic_culprits"] = []
        output["failure_context"] = None
    return output


def _improve_or_queue(
    state: GraphState,
    alpha_agent: AlphaAgent | None = None,
    planner: ExperimentPlanner | None = None,
) -> GraphState:
    """Backward-compatible wrapper executing analysis and research decision."""
    state_after_analysis = _analyze(state)
    merged = cast(GraphState, {**state, **state_after_analysis})
    return _research_decision(merged, alpha_agent=alpha_agent, planner=planner)


class StrategicDecisionService:
    """Deep application service encapsulating strategist reflection, disposition,
    crossover fallback, exploration jump, and candidate queue management (ADR-211, codebase-design)."""

    def __init__(
        self,
        alpha_agent: AlphaAgent | None = None,
        planner: ExperimentPlanner | None = None,
    ) -> None:
        self.alpha_agent = alpha_agent
        self.planner = planner

    def decide(self, state: GraphState | GraphStateModel) -> dict[str, Any]:
        """Execute decision pipeline on state or model, returning update mapping."""
        raw_state = state.to_state() if isinstance(state, GraphStateModel) else state
        return dict(
            _research_decision(
                raw_state, alpha_agent=self.alpha_agent, planner=self.planner
            )
        )


research_decision_node = _research_decision

__all__ = [
    "StrategicDecisionService",
    "_browser_submit",
    "_improve_or_queue",
    "_inner_research_decision_impl",
    "_optimize_agent",
    "_promotion_agent",
    "_research_decision",
    "_research_decision_impl",
    "_robustness_agent",
    "_submit_preflight_full",
    "compute_adaptive_rollback_ceiling",
    "compute_motif_signature",
    "compute_refinement_depth",
    "research_decision_node",
]
