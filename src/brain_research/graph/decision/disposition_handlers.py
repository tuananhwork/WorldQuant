"""Decision service disposition handlers: _ResearchDecisionStageDispositionHandlers."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any, cast

from brain_research.domain.policy_thresholds import resolve_policy_thresholds

if TYPE_CHECKING:
    pass
from brain_research.application.routing_policy import (
    current_is_near_pass,
    evaluation_belongs_to_candidate,
)
from brain_research.domain.alpha import (
    ExpressionCompiler,
    default_catalog,
)
from brain_research.domain.alpha_diagnostics import (
    _extract_failed_checks_and_cues as _extract_failed_checks_and_cues,
)
from brain_research.domain.alpha_diagnostics import (
    normalize_failure_check_key as normalize_failure_check_key,
)
from brain_research.domain.models import (
    AlphaCandidate,
    CandidateExperiment,
    ExperimentDecision,
)
from brain_research.domain.models_core import RunStatus
from brain_research.domain.run_state import (
    GraphState,
    bound_errors,
    make_terminal_summary,
)
from brain_research.graph.decision.rollback_and_queue import (
    _ResearchDecisionStageRollbackAndQueue,
)
from brain_research.graph.decision.support import (
    _is_valid_promote_target,
    _promote_experiment,
    _resolve_status_for_running,
    compute_motif_signature,
)
from brain_research.graph.iteration import next_iteration_id
from brain_research.graph.nodes.common import (
    _with_event,
)
from brain_research.graph.operation_keys import _run_budget_expired
from brain_research.llm_contracts.strategist import StrategicDecisionType

logger = logging.getLogger(__name__)


class _ResearchDecisionStageDispositionHandlers(_ResearchDecisionStageRollbackAndQueue):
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

    def _hypothesis_budget_breaker(self) -> GraphState | None:
        """Draw a new hypothesis once the current one spent its experiment budget. [POLICY:HYPOTHESIS_BREADTH]"""
        cap = self.current.policy.limits.max_hypothesis_experiments
        hypothesis = self.current.current_hypothesis
        if not cap or hypothesis is None:
            return None
        if self.current.evaluation is not None and self.current.evaluation.passed:
            return None
        spent = sum(
            1
            for experiment in self.current.experiments
            if experiment.hypothesis_id == hypothesis.hypothesis_id
        )
        if spent < cap:
            return None
        # A hypothesis that is still producing its best results keeps a bounded extension,
        # so a near-pass found at the budget edge is refined instead of abandoned.
        if spent < cap + max(cap // 2, 1) and self._hypothesis_still_promising(
            hypothesis.hypothesis_id
        ):
            logger.info(
                "[HypothesisBudget] %s at %d/%d experiments is still improving or near-pass; extending.",
                hypothesis.hypothesis_id,
                spent,
                cap,
            )
            return None
        reason = "HYPOTHESIS_EXPERIMENT_BUDGET_EXHAUSTED"
        logger.info(
            "[HypothesisBudget] %s used %d/%d experiments without passing; drawing a new hypothesis.",
            hypothesis.hypothesis_id,
            spent,
            cap,
        )
        self.output = _with_event(
            self.current,
            "research_decision",
            "DECISION_MADE",
            decision=ExperimentDecision.NEW_HYPOTHESIS.value,
            reason=reason,
            candidate_id=self.current.candidate_id,
        )
        self.output.update(
            {
                "research_decision": ExperimentDecision.NEW_HYPOTHESIS.value,
                "research_decision_reason": reason,
                "status": _resolve_status_for_running(self.current),
            }
        )
        return self.output

    def _hypothesis_still_promising(self, hypothesis_id: str) -> bool:
        """Current candidate is a near-pass or set a new best Sharpe for its hypothesis."""
        from brain_research.config import load_settings

        if current_is_near_pass(self.current, load_settings()):
            return True
        if self.current.simulation is None or self.current.candidate is None:
            return False
        sharpe = float(
            (self.current.simulation.metrics or {}).get("sharpe", 0.0) or 0.0
        )
        prior = [
            float(experiment.metrics.get("sharpe", 0.0) or 0.0)
            for experiment in self.current.experiments
            if experiment.hypothesis_id == hypothesis_id
            and experiment.candidate.candidate_id != self.current.candidate.candidate_id
        ]
        return sharpe > 0.0 and (not prior or sharpe > max(prior))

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
            from brain_research.graph.nodes.persistence_routes import (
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
