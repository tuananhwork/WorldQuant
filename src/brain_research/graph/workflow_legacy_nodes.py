"""Workflow legacy nodes helpers split from workflow."""

from __future__ import annotations

import hashlib
import json
import logging
from datetime import timedelta
from typing import Any, Callable

from brain_research.application.contracts import (
    BrowserAdapter,
    BrowserOperationTimeoutError,
    SubmissionStore,
)
from brain_research.application.pipeline_feasibility import ExpressionFeasibilityGate
from brain_research.application.pipeline_intent_mapper import FieldIntentMapper
from brain_research.application.submission import SubmissionService
from brain_research.domain.alpha import default_catalog
from brain_research.domain.evaluation_submission import (
    evaluate_submission_qualification,
)
from brain_research.domain.memory import ResearchMemory
from brain_research.domain.models import AlphaCandidate
from brain_research.domain.models_core import (
    DEFAULT_SIMULATION_SETTINGS,
    CandidateStatus,
    ExecutionMode,
    ExternalOperationStatus,
    RunStatus,
    SubmissionStatus,
    utc_now,
)
from brain_research.domain.models_execution import (
    ExternalOperation,
    SimulationRequest,
    SimulationResult,
    SubmissionRequest,
)
from brain_research.domain.models_research import (
    CanonicalHypothesisCard,
    FieldIntentMap,
)
from brain_research.domain.unit_validation import candidate_validation_errors
from brain_research.graph.state import (
    MAX_STATE_ERRORS,
    GraphState,
    GraphStateModel,
    bound_list,
    make_failure_context,
    make_terminal_summary,
    pipeline_mode_for_run,
)
from brain_research.graph.workflow_events import (
    _with_event,
)

logger = logging.getLogger(__name__)


def _simulation_operation_key(run_id: str, iteration_id: str, candidate_id: str) -> str:
    """Build a bounded, candidate-specific idempotency key."""

    raw = f"{run_id}:{iteration_id}:simulation:{candidate_id}"
    if len(raw) <= 256:
        return raw
    return f"simulation:{hashlib.sha256(raw.encode()).hexdigest()}"


def _submission_operation_key(run_id: str, iteration_id: str, candidate_id: str) -> str:
    """Build a bounded idempotency key for the external submit operation."""

    raw = f"{run_id}:{iteration_id}:submit:{candidate_id}"
    if len(raw) <= 256:
        return raw
    return f"submit:{hashlib.sha256(raw.encode()).hexdigest()}"


def _simulation_request_hash(request: SimulationRequest) -> str:
    """Hash the exact expression/settings intent without storing secrets."""

    payload = json.dumps(
        request.model_dump(mode="json"), sort_keys=True, separators=(",", ":")
    ).encode()
    return hashlib.sha256(payload).hexdigest()


def _run_budget_expired(state: GraphStateModel) -> bool:
    """Return whether the immutable run duration budget has elapsed."""

    limit = state.policy.limits.max_duration_seconds
    return utc_now() > state.started_at + timedelta(seconds=limit)


class _LegacyBrowserSimulateStage:
    """Phase state for one `node` pass of `_browser_simulate` (method-object form)."""

    def __init__(self, browser: Any) -> None:
        self.browser = browser
        self.intent_map: FieldIntentMap | None = None
        self.candidate: AlphaCandidate
        self.card: CanonicalHypothesisCard
        self.result: SimulationResult

    def run(self, state: GraphState) -> GraphState:
        self.state = state
        self.current = GraphStateModel.from_state(self.state)
        if _run_budget_expired(self.current):
            self.output = _with_event(
                self.current,
                "browser_simulate",
                "BUDGET_EXCEEDED",
                budget="duration",
            )
            self.output["status"] = RunStatus.BLOCKED.value
            self.output["errors"] = bound_list(
                [*self.current.errors, "run duration budget exceeded"],
                MAX_STATE_ERRORS,
            )
            return self.output
        if self.current.candidate is None:
            self.output = _with_event(
                self.current,
                "browser_simulate",
                "SIMULATION_BLOCKED",
                reason="MISSING_CANDIDATE",
            )
            self.output["status"] = RunStatus.BLOCKED.value
            return self.output
        self.candidate = self.current.candidate
        if self.current.hypothesis_card is not None:
            self.card = self.current.hypothesis_card
            self._run_feasibility_gate()
            early = self._apply_gate_admission()
            if early is not None:
                return early
        self.semantic_errors = candidate_validation_errors(
            self.candidate.expression, self.current.catalog or default_catalog()
        )
        if self.semantic_errors:
            self.output = _with_event(
                self.current,
                "browser_simulate",
                "SEMANTIC_VALIDATION_FAILED",
                errors=self.semantic_errors,
            )
            self.output["status"] = RunStatus.BLOCKED.value
            self.output["errors"] = bound_list(
                [*self.current.errors, *self.semantic_errors], MAX_STATE_ERRORS
            )
            return self.output
        self.request = SimulationRequest(
            operation_key=_simulation_operation_key(
                self.current.run_id,
                self.current.iteration_id,
                self.candidate.candidate_id,
            ),
            candidate_id=self.candidate.candidate_id,
            expression=self.candidate.expression,
            settings=self.current.simulation_settings
            or dict(DEFAULT_SIMULATION_SETTINGS),
        )
        try:
            self.result = self.browser.simulate(self.request)
        except BrowserOperationTimeoutError as exc:
            return self._record_timeout(exc)

        return self._record_result()

    def _run_feasibility_gate(self) -> None:
        """Map field intents and run the expression feasibility gate."""
        self.mode = pipeline_mode_for_run(
            self.current.run_id, self.current.pipeline_v2_mode
        )
        self.intent_map = FieldIntentMapper(
            self.current.catalog or default_catalog(), mode=self.mode.value
        ).map(
            self.card,
            excluded_field_names=self.current.excluded_field_names,
        )
        self.gate = ExpressionFeasibilityGate(
            self.current.catalog or default_catalog(), mode=self.mode.value
        ).check(
            self.card,
            self.candidate.expression,
            field_intent_map=self.intent_map,
            structured_hypothesis=self.current.current_hypothesis,
            packet=self.current.research_packet,
            prior_experiments=self.current.experiments,
            prior_fingerprints=[
                experiment.candidate.fingerprint
                for experiment in self.current.experiments
            ],
            settings=self.current.simulation_settings,
        )
        self.gate_admitted = self.gate.passed or bool(
            getattr(self.gate, "simulation_allowed", False)
        )
        self.is_mutation_variant = bool(
            any(
                isinstance(tok, str)
                and (
                    tok.startswith("opt-s")
                    or tok.startswith("refine")
                    or tok in ("mutate", "llm_refinement")
                    or "refinement" in tok
                )
                for tok in (self.candidate.lineage or [])
            )
            or "refine" in self.candidate.candidate_id
            or "mut" in self.candidate.candidate_id
            or (
                self.current.parent_candidate is not None
                or str(self.current.research_decision)
                in ("MUTATE_CANDIDATE", "REFINE", "DEEP_REFINE")
            )
        )

    def _apply_gate_admission(self) -> GraphState | None:
        """Admit mutation variants past the gate or block the candidate."""
        if not self.gate_admitted and self.is_mutation_variant:
            self.cat = self.current.catalog or default_catalog()
            self.used_f = self.gate.coverage.used_fields if self.gate.coverage else []
            self.has_invalid_fields = any(
                f not in getattr(self.cat, "field_map", {})
                for f in self.used_f
                if f
                and f.lower()
                not in {
                    "open",
                    "close",
                    "high",
                    "low",
                    "volume",
                    "vwap",
                    "returns",
                    "cap",
                    "market_cap",
                    "adv20",
                    "subindustry",
                    "industry",
                    "sector",
                }
            )
            if not self.has_invalid_fields and self.gate.blocking_gate in {
                "REQUIRED_INTENT_COVERAGE",
                "FIELD_COVERAGE",
                None,
            }:
                self.gate_admitted = True

        if not self.gate_admitted:
            assert self.intent_map is not None
            self.output = _with_event(
                self.current,
                "browser_simulate",
                "EXPRESSION_GATE_BLOCKED",
                gate=self.gate.blocking_gate,
                reasons=self.gate.reasons,
                field_gate_status=self.intent_map.status.value,
            )
            self.output.update(
                {
                    "status": RunStatus.BLOCKED.value,
                    "field_intent_map": self.intent_map.model_dump(mode="json"),
                    "expression_coverage": self.gate.coverage.model_dump(mode="json"),
                    "candidate": self.candidate.model_copy(
                        update={"status": CandidateStatus.BLOCKED}
                    ).model_dump(mode="json"),
                    "errors": bound_list(
                        [*self.current.errors, *self.gate.reasons], MAX_STATE_ERRORS
                    ),
                }
            )
            return self.output
        return None

    def _record_timeout(self, exc: Any) -> GraphState:
        """Record an unknown external result after a browser timeout."""
        self.simulation_payload = {
            "operation_key": exc.operation_key,
            "candidate_id": self.candidate.candidate_id,
            "status": ExternalOperationStatus.UNKNOWN_EXTERNAL_RESULT.value,
            "execution_mode": ExecutionMode.UNKNOWN_EXTERNAL_RESULT.value,
            "error_code": "BROWSER_TIMEOUT",
        }
        self.operation = ExternalOperation(
            operation_key=exc.operation_key,
            operation_type="SIMULATE",
            status=ExternalOperationStatus.UNKNOWN_EXTERNAL_RESULT,
            request_hash=_simulation_request_hash(self.request),
        )
        self.output = _with_event(
            self.current,
            "browser_simulate",
            "EXTERNAL_RESULT_UNKNOWN",
            reason="BROWSER_TIMEOUT",
        )
        self.output.update(
            {
                "simulation": self.simulation_payload,
                "last_external_operation": self.operation.model_dump(mode="json"),
                "graph_status": RunStatus.UNKNOWN_EXTERNAL_RESULT.value,
                "simulation_status": ExternalOperationStatus.UNKNOWN_EXTERNAL_RESULT.value,
                "extraction_status": "UNKNOWN",
                "evaluation_status": "SKIPPED",
                "failure_context": make_failure_context(
                    self.current, "BROWSER_TIMEOUT"
                ).model_dump(mode="json"),
                "status": RunStatus.UNKNOWN_EXTERNAL_RESULT.value,
            }
        )
        return self.output

    def _record_result(self) -> GraphState:
        """Record the reconciled simulation result in the output."""
        self.operation = ExternalOperation(
            operation_key=self.result.operation_key,
            operation_type="SIMULATE",
            status=self.result.status,
            request_hash=_simulation_request_hash(self.request),
            external_id=self.result.external_id,
            evidence_refs=self.result.evidence_refs,
            completed_at=self.result.observed_at,
        )
        self.output = _with_event(
            self.current,
            "browser_simulate",
            "EXTERNAL_RESULT_RECONCILED",
            status=self.result.status.value,
        )
        self.failure_context = self.result.failure_context
        self.extraction_status = (
            "COMPLETED"
            if self.result.status == ExternalOperationStatus.SUCCEEDED
            and (self.result.metrics or self.result.metric_sets)
            else "FAILED"
            if self.result.status == ExternalOperationStatus.FAILED
            else "UNKNOWN"
        )
        self.output.update(
            {
                "simulation": self.result.model_dump(mode="json"),
                "last_external_operation": self.operation.model_dump(mode="json"),
                "graph_status": RunStatus.RUNNING.value
                if self.result.status == ExternalOperationStatus.SUCCEEDED
                else RunStatus.FAILED.value,
                "simulation_status": self.result.status.value,
                "extraction_status": self.extraction_status,
                "evaluation_status": "PENDING"
                if self.result.status == ExternalOperationStatus.SUCCEEDED
                else "SKIPPED",
                "status": RunStatus.RUNNING.value
                if self.result.status == ExternalOperationStatus.SUCCEEDED
                else RunStatus.FAILED.value,
            }
        )
        if self.intent_map is not None:
            self.output["field_intent_map"] = self.intent_map.model_dump(mode="json")
        if self.result.status == ExternalOperationStatus.FAILED:
            self.output["failure_context"] = (
                self.failure_context
                or make_failure_context(
                    self.current, self.result.error_code or "SIMULATION_FAILED"
                )
            ).model_dump(mode="json")
        return self.output


def _reconcile(state: GraphState) -> GraphState:
    current = GraphStateModel.from_state(state)
    unknown_simulation = bool(
        current.simulation
        and current.simulation.status == ExternalOperationStatus.UNKNOWN_EXTERNAL_RESULT
    )
    unknown_submission = bool(
        current.submission
        and current.submission.status == SubmissionStatus.UNKNOWN_EXTERNAL_RESULT
    )
    if unknown_simulation:
        status = RunStatus.NEEDS_REVIEW
        terminal_reason = "SIMULATION_EXTERNAL_RESULT_UNKNOWN"
    elif unknown_submission:
        status = RunStatus.NEEDS_REVIEW
        terminal_reason = "SUBMISSION_EXTERNAL_RESULT_UNKNOWN"
    elif current.submission and current.submission.status == SubmissionStatus.SUCCEEDED:
        status = RunStatus.COMPLETED
        terminal_reason = "SUBMISSION_RECONCILED"
    else:
        status = current.status
        terminal_reason = None
    queue_remaining = len(current.candidate_queue)
    resumable = queue_remaining > 0
    result = _with_event(
        current,
        "reconcile",
        "STATE_RECONCILED",
        status=status.value,
        reason=terminal_reason,
        queue_remaining=queue_remaining,
        resumable=resumable,
    )
    result.update(
        {
            "status": status.value,
            "candidate_queue": [
                candidate.model_dump(mode="json")
                for candidate in current.candidate_queue
            ],
            "next_candidate_queued": current.next_candidate_queued,
        }
    )
    if status == RunStatus.NEEDS_REVIEW:
        result["graph_status"] = status.value
        result["terminal_summary"] = make_terminal_summary(
            current,
            terminal_gate="reconcile",
            terminal_reason=terminal_reason or "EXTERNAL_RESULT_UNKNOWN",
            simulation_attempted=current.simulation is not None,
            simulation_status=(
                current.simulation.status.value
                if current.simulation is not None
                else None
            ),
            evaluation_status=current.evaluation_status or "SKIPPED",
            submission_attempted=current.submission is not None,
            submission_status=(
                current.submission.status.value
                if current.submission is not None
                else "NOT_SUBMITTED"
            ),
            queue_remaining=queue_remaining,
            resumable=resumable,
        ).model_dump(mode="json")
    return result


def _preflight_blocked(
    current: GraphStateModel, reason: str, **payload: Any
) -> GraphState:
    """Build a blocked submit_preflight output with the given reason."""
    output = _with_event(
        current, "submit_preflight", "SUBMISSION_BLOCKED", reason=reason, **payload
    )
    output["status"] = RunStatus.BLOCKED.value
    return output


def _harvest_memory_payload(
    current: GraphStateModel, active_candidate: AlphaCandidate | None
) -> dict[str, Any]:
    """Fold a harvested candidate into research memory so later iterations retain it."""
    # Record harvested candidate into research memory so subsequent iterations retain it
    mem_payload = current.research_memory
    if isinstance(mem_payload, ResearchMemory):
        mem_dict = mem_payload.model_dump(mode="json")
    elif isinstance(mem_payload, dict):
        mem_dict = dict(mem_payload)
    else:
        mem_dict = {}

    if active_candidate is not None:
        submitted_alphas = list(mem_dict.get("submitted_alpha_exprs") or [])
        if active_candidate.expression not in submitted_alphas:
            submitted_alphas.append(active_candidate.expression)
        mem_dict["submitted_alpha_exprs"] = submitted_alphas

        promising_alphas = list(mem_dict.get("promising_alphas") or [])
        if active_candidate.expression not in promising_alphas:
            promising_alphas.append(active_candidate.expression)
        mem_dict["promising_alphas"] = promising_alphas

        sh_val = float(
            (current.simulation.metrics if current.simulation else {}).get(
                "sharpe", 0.0
            )
            or 0.0
        )
        fit_val = float(
            (current.simulation.metrics if current.simulation else {}).get(
                "fitness", 0.0
            )
            or 0.0
        )
        findings_list = list(mem_dict.get("findings") or [])
        findings_list.append(
            {
                "finding_id": f"find-harvest-{active_candidate.candidate_id[:16]}",
                "hypothesis_id": getattr(active_candidate, "hypothesis_id", None)
                or "hyp-harvested",
                "conclusion": f"Alpha candidate {active_candidate.candidate_id} (Sharpe={sh_val:.2f}, Fitness={fit_val:.2f}) passed all policy criteria and was harvested (PENDING_APPROVAL).",
                "failure_patterns": [],
            }
        )
        mem_dict["findings"] = findings_list
    return mem_dict


def _submit_preflight(state: GraphState) -> GraphState:
    current = GraphStateModel.from_state(state)
    if not current.policy.submit_contract_verified:
        return _preflight_blocked(current, "SUBMIT_CONTRACT_UNVERIFIED")
    if not current.policy.autonomous_submit_enabled:
        # ADR-134: Autonomous Harvester Mode (Policy-Deferred Submission)
        result = _with_event(
            current, "submit_preflight", "SUBMISSION_BLOCKED", reason="POLICY_DISABLED"
        )
        result["status"] = RunStatus.COMPLETED_WITHOUT_SUBMISSION.value
        result["research_memory"] = _harvest_memory_payload(current, current.candidate)
        return result
    if current.simulation is None or not current.simulation.evidence_refs:
        return _preflight_blocked(current, "MISSING_EVIDENCE")
    if current.simulation.alpha_id is None:
        return _preflight_blocked(current, "MISSING_ALPHA_ID")
    qual_reasons = evaluate_submission_qualification(
        simulation=current.simulation,
        evaluation=current.evaluation,
        policy=current.evaluation_policy
        if hasattr(current, "evaluation_policy")
        else None,
        strict_holdout=True,
    )
    if qual_reasons:
        return _preflight_blocked(current, qual_reasons[0], reasons=qual_reasons)
    if current.candidate is None:
        return _preflight_blocked(current, "MISSING_CANDIDATE")
    request = SubmissionRequest(
        operation_key=_submission_operation_key(
            current.run_id,
            current.iteration_id,
            current.candidate.candidate_id,
        ),
        candidate_id=current.candidate.candidate_id,
        candidate_fingerprint=current.candidate.fingerprint,
        policy_version=current.policy.version,
        evidence_refs=current.simulation.evidence_refs,
        autonomous_submit_enabled=True,
        expression=current.candidate.expression,
        alpha_id=current.simulation.alpha_id,
        settings=(
            current.simulation.settings
            or current.simulation_settings
            or dict(DEFAULT_SIMULATION_SETTINGS)
        ),
    )
    result = _with_event(
        current,
        "submit_preflight",
        "SUBMISSION_APPROVED",
        operation_key=request.operation_key,
    )
    result.update(
        {
            "submission_request": request.model_dump(mode="json"),
            "status": RunStatus.RUNNING.value,
        }
    )
    return result


def _browser_submit(
    browser: BrowserAdapter, store: SubmissionStore
) -> Callable[[GraphState], GraphState]:
    service = SubmissionService(store, browser)

    def node(state: GraphState) -> GraphState:
        current = GraphStateModel.from_state(state)
        if current.submission_request is None:
            output = _with_event(current, "browser_submit", "SUBMISSION_SKIPPED")
            output["status"] = RunStatus.BLOCKED.value
            return output
        if _run_budget_expired(current):
            output = _with_event(
                current,
                "browser_submit",
                "BUDGET_EXCEEDED",
                budget="duration",
            )
            output["status"] = RunStatus.BLOCKED.value
            return output
        try:
            submission_result = service.submit(current.submission_request)
        except BrowserOperationTimeoutError:
            raise
        except Exception as exc:
            context = make_failure_context(
                current, f"SUBMISSION_FAILED:{type(exc).__name__}"
            )
            output = _with_event(
                current, "browser_submit", "SUBMISSION_FAILED", reason=str(exc)
            )
            output.update(
                {
                    "failure_context": context.model_dump(mode="json"),
                    "evaluation_status": current.evaluation_status or "COMPLETED",
                    "status": RunStatus.FAILED.value,
                }
            )
            return output
        operation_status = (
            ExternalOperationStatus.UNKNOWN_EXTERNAL_RESULT
            if submission_result.status == SubmissionStatus.UNKNOWN_EXTERNAL_RESULT
            else ExternalOperationStatus.FAILED
            if submission_result.status == SubmissionStatus.FAILED
            else ExternalOperationStatus.SUCCEEDED
        )
        operation = ExternalOperation(
            operation_key=submission_result.operation_key,
            operation_type="SUBMIT_ALPHA",
            status=operation_status,
            request_hash=submission_result.request_hash,
            external_id=submission_result.external_id,
            evidence_refs=submission_result.evidence_refs,
        )
        run_status = (
            RunStatus.UNKNOWN_EXTERNAL_RESULT.value
            if submission_result.status == SubmissionStatus.UNKNOWN_EXTERNAL_RESULT
            else RunStatus.FAILED.value
            if submission_result.status == SubmissionStatus.FAILED
            else RunStatus.RUNNING.value
        )
        output = _with_event(
            current,
            "browser_submit",
            "SUBMISSION_RECORDED",
            status=submission_result.status.value,
        )
        output.update(
            {
                "submission": submission_result.model_dump(mode="json"),
                "last_external_operation": operation.model_dump(mode="json"),
                "status": run_status,
            }
        )
        if submission_result.status == SubmissionStatus.FAILED:
            output["failure_context"] = (
                submission_result.failure_context
                or make_failure_context(current, "SUBMISSION_FAILED")
            ).model_dump(mode="json")
        return output

    return node
