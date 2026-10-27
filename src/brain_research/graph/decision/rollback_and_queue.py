"""Decision service rollback and queue: _ResearchDecisionStageRollbackAndQueue."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any, cast

if TYPE_CHECKING:
    pass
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
from brain_research.domain.models import AlphaCandidate, ExperimentDecision
from brain_research.domain.models_research import ResearchHypothesis
from brain_research.domain.run_state import (
    GraphState,
)
from brain_research.graph.decision.base import _ResearchDecisionStageBase
from brain_research.graph.decision.support import (
    _resolve_status_for_running,
    compute_adaptive_rollback_ceiling,
)
from brain_research.graph.iteration import next_iteration_id
from brain_research.graph.nodes.common import (
    _with_event,
)
from brain_research.llm_contracts.strategist import (
    StrategicDecisionType,
    StrategicDirective,
    SynthesisReflectionDecision,
)

logger = logging.getLogger(__name__)


class _ResearchDecisionStageRollbackAndQueue(_ResearchDecisionStageBase):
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
                from brain_research.application.context_compiler_compression import (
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
