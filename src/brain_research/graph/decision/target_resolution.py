"""Decision service target resolution: _ResearchDecisionStageTargetResolution."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any, cast

if TYPE_CHECKING:
    pass
from brain_research.application.pipeline_intent_mapper import FieldIntentMapper
from brain_research.application.routing_policy import (
    evaluation_belongs_to_candidate,
    harvested_candidate_ids,
    optimizer_route,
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
    ExperimentDecision,
    ExperimentType,
)
from brain_research.domain.policy_thresholds import resolve_policy_thresholds
from brain_research.domain.run_events import PROGRESS_LOGGER_NAME
from brain_research.domain.run_state import (
    GraphState,
    pipeline_mode_for_run,
)
from brain_research.graph.decision.disposition_handlers import (
    _ResearchDecisionStageDispositionHandlers,
)
from brain_research.graph.decision.support import (
    _near_pass_shortcut_blocked,
    _resolve_status_for_running,
)
from brain_research.graph.iteration import next_iteration_id
from brain_research.graph.nodes.common import (
    _candidate_is_noop_for_current_request,
    _with_event,
    safe_candidate_id,
)
from brain_research.graph.operation_keys import _run_budget_expired
from brain_research.llm_contracts.strategist import SynthesisReflectionDecision

logger = logging.getLogger(__name__)


class _ResearchDecisionStageTargetResolution(_ResearchDecisionStageDispositionHandlers):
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

    def _resolve_target_candidate(self) -> None:
        """Resolve the candidate the strategist wants refined (or the peak candidate). [5.4 DEEP_REFINE / ORTHOGONAL_PIVOT / EXPLORATION_JUMP / CONTINUE_HYPOTHESIS / MUTATE Target candidate resolution with lineage peak rollback]"""
        assert self.reflection_decision is not None
        self.target_cand: AlphaCandidate | None = None
        self.is_peak_rollback = False
        self._resolve_explicit_target()

        self._find_peak_candidate()

        self._prefer_strong_target()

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

    def _route_viable_for_optimizer(self) -> GraphState | None:
        """Route a viable candidate to the optimizer with refined candidates preserved."""
        from brain_research.config import load_settings as _load_routing_settings

        self.is_candidate_viable_for_opt = bool(
            self.current.candidate
            and self.current.evaluation
            and not self.has_candidate_optimized
            and not self.has_subuniverse_failure
            # [GUARD:OPTIMIZER_ROUTE] Same viability policy the optimizer node applies;
            # otherwise the candidate is routed there only to be skipped as NOT_VIABLE.
            and optimizer_route(self.current, _load_routing_settings()) is not None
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

    def _find_winning_candidate(self) -> None:
        """Locate the passed candidate that should be promoted, if any."""
        self.winning_cand: AlphaCandidate | None = None
        self.winning_sim: Any = None
        self.winning_eval: Any = None
        # [GUARD:HARVESTED_ONCE] A harvested alpha (submit blocked by policy) is done;
        # promoting it again re-ran optimize/robustness for nothing (run43, 88RAvV27).
        harvested = harvested_candidate_ids(self.current)
        if (
            self.current.candidate
            and self.current.candidate.candidate_id not in harvested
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
                    and exp.candidate.candidate_id not in harvested
                    and exp.evaluation
                    and getattr(exp.evaluation, "passed", False)
                ):
                    self.winning_cand = exp.candidate
                    self.winning_sim = exp.simulation
                    self.winning_eval = exp.evaluation
                    break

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

    def _prefer_strong_target(self) -> None:
        """Refine the hypothesis peak when the chosen target is clearly weaker. [POLICY:TARGET_STRENGTH]

        Refining a parent at Sharpe >= 0.8x the policy minimum reached the minimum in ~19% of
        simulations versus 0-2% for weaker parents (runs 31-40), so a strategist-named target
        that trails a viable peak by more than 0.1x the minimum yields to the peak.
        """
        if self.target_cand is None or self.peak_exp is None:
            return
        if self.peak_exp.candidate is None:
            return
        if self.peak_exp.candidate.candidate_id == self.target_cand.candidate_id:
            return
        min_sharpe = resolve_policy_thresholds(
            self.current.evaluation_policy
        ).min_sharpe
        target_sharpe = self._known_sharpe(self.target_cand.candidate_id)
        if self.peak_sharpe < 0.8 * min_sharpe or target_sharpe is None:
            return
        if abs(target_sharpe) < self.peak_sharpe - 0.1 * min_sharpe:
            logging.getLogger(PROGRESS_LOGGER_NAME).info(
                "[TargetStrength] refining peak %s (Sharpe %.2f) instead of %s (Sharpe %.2f).",
                self.peak_exp.candidate.candidate_id,
                self.peak_sharpe,
                self.target_cand.candidate_id,
                target_sharpe,
            )
            self.target_cand = self.peak_exp.candidate
            self.is_peak_rollback = True

    def _known_sharpe(self, candidate_id: str) -> float | None:
        """Sharpe of a simulated candidate of this run, if known."""
        for exp in self.current.experiments:
            if exp.candidate is not None and exp.candidate.candidate_id == candidate_id:
                value = (exp.metrics or {}).get("sharpe")
                return float(value) if value is not None else None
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
                intent_hints=self.current.intent_field_hints,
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
                self._compile_plan_candidate()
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

                self._apply_injected_plan_output()
                return self.output
        return None

    def _compile_plan_candidate(self) -> None:
        """Compile the validated plan expression into a candidate bound to the plan."""
        assert self.current.current_hypothesis is not None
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
        self.compiled = self.compiled.model_copy(update={"plan_id": self.plan.plan_id})

    def _apply_injected_plan_output(self) -> None:
        """Write the planner-proposed experiment into the decision output."""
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
