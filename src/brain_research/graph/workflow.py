"""Minimal durable LangGraph workflow with safe external-operation semantics."""

from __future__ import annotations

import hashlib
import json
import logging
import uuid
from datetime import timedelta
from typing import Any, Callable, Literal, cast

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph

from brain_research.adapters.browser import InMemorySubmissionStore
from brain_research.application.contracts import (
    BrowserAdapter,
    BrowserOperationTimeoutError,
    SubmissionStore,
)
from brain_research.application.pipeline_feasibility import ExpressionFeasibilityGate
from brain_research.application.pipeline_intent_mapper import FieldIntentMapper
from brain_research.application.submission import SubmissionService
from brain_research.application.tracing import traced_graph_node
from brain_research.domain.alpha import default_catalog
from brain_research.domain.evaluation import (
    evaluate_submission_qualification,
)
from brain_research.domain.memory import ResearchMemory
from brain_research.domain.models import AlphaCandidate
from brain_research.domain.models_core import (
    DEFAULT_SIMULATION_SETTINGS,
    AuditEvent,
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
from brain_research.domain.observability import make_decision_audit
from brain_research.domain.unit_validation import candidate_validation_errors
from brain_research.graph.state import (
    MAX_STATE_AUDIT_EVENTS,
    MAX_STATE_ERRORS,
    GraphState,
    GraphStateModel,
    bound_list,
    bound_payload,
    make_failure_context,
    make_terminal_summary,
    pipeline_mode_for_run,
)

logger = logging.getLogger(__name__)


def next_iteration_id(current_iteration_id: str | None) -> str:
    """Increment iteration ID safely (e.g. 'iteration-1' -> 'iteration-2')."""
    if not current_iteration_id:
        return "iteration-1"
    if (
        "-" in current_iteration_id
        and current_iteration_id.rsplit("-", 1)[-1].isdigit()
    ):
        prefix, num_str = current_iteration_id.rsplit("-", 1)
        return f"{prefix}-{int(num_str) + 1}"
    if current_iteration_id.isdigit():
        return f"iteration-{int(current_iteration_id) + 1}"
    return f"{current_iteration_id}-iter"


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


def _event(
    state: GraphStateModel, node: str, event_type: str, **payload: Any
) -> dict[str, Any]:
    """Create a redactable audit event for a node transition."""

    bounded_pl = bound_payload(payload)
    event_now = utc_now().isoformat()
    entropy = uuid.uuid4().hex[:8]
    event_identity = (
        f"{state.run_id}|{state.iteration_id}|{len(state.audit_events) + 1}|"
        f"{node}|{event_type}|{event_now}|{entropy}"
    )
    return {
        "event_id": hashlib.sha256(event_identity.encode()).hexdigest(),
        "run_id": state.run_id,
        "node": node,
        "event_type": event_type,
        "payload": bounded_pl,
        "occurred_at": event_now,
    }


def _hash_event(event: dict[str, Any], previous_hash: str) -> str:
    """Hash an audit event (identity, type, payload) chained to the previous event."""
    return hashlib.sha256(
        json.dumps(
            {
                "event_id": event["event_id"],
                "event_type": event["event_type"],
                "payload": event["payload"],
                "previous_hash": previous_hash,
            },
            sort_keys=True,
            separators=(",", ":"),
        ).encode()
    ).hexdigest()


def _lineage_payload(state: GraphStateModel, payload: dict[str, Any]) -> dict[str, Any]:
    """Bound the payload and stamp the immutable hypothesis/card/pipeline identity.

    Every node event carries the identity when present; this prevents lineage from
    disappearing between planner/generator and external-operation spans.
    """
    bounded_pl = bound_payload(payload)
    if state.current_hypothesis is not None:
        bounded_pl.setdefault("hypothesis_id", state.current_hypothesis.hypothesis_id)
    if state.hypothesis_card is not None:
        bounded_pl.setdefault("card_hash", state.hypothesis_card.card_hash)
    if state.pipeline_v2_mode is not None:
        bounded_pl.setdefault(
            "pipeline_v2_mode",
            str(
                state.pipeline_v2_mode.value
                if hasattr(state.pipeline_v2_mode, "value")
                else state.pipeline_v2_mode
            ),
        )
    return bounded_pl


def _attach_decision_provenance(
    event: dict[str, Any],
    state: GraphStateModel,
    node: str,
    bounded_pl: dict[str, Any],
) -> None:
    """Decision audits carry explicit provenance while retaining legacy callers.

    The fallback names the graph state (not a fabricated outcome) and uses
    observable IDs available at this transition.
    """
    evidence_ids = bounded_pl.get("evidence_ids")
    if not isinstance(evidence_ids, list) or not evidence_ids:
        evidence_ids = [
            str(value)
            for value in (
                getattr(state.current_experiment, "experiment_id", None),
                getattr(state.current_hypothesis, "hypothesis_id", None),
                getattr(state.candidate, "candidate_id", None),
            )
            if value
        ]
    event["payload"]["evidence_source"] = str(
        bounded_pl.get("evidence_source") or "graph_state"
    )
    event["payload"]["evidence_ids"] = evidence_ids
    event["payload"]["evidence_complete"] = bool(evidence_ids)
    decision_audit = make_decision_audit(
        node=node,
        decision=str(bounded_pl.get("decision") or event["event_type"]),
        evidence_source=event["payload"]["evidence_source"],
        evidence_ids=evidence_ids,
    )
    event["payload"]["decision_audit_id"] = decision_audit.decision_id


def _event_trace_context(state: GraphStateModel) -> dict[str, Any]:
    """Merge the active trace context with the hypothesis/card identity."""
    trace_context = dict(state.trace_context or {})
    if not trace_context or "trace_id" not in trace_context:
        try:
            from brain_research.application.tracing import get_active_trace_context

            act_ctx = get_active_trace_context()
            if act_ctx:
                trace_context.update(act_ctx)
        except Exception:
            logger.debug("Suppressed exception in _with_event()", exc_info=True)
    if state.current_hypothesis is not None:
        trace_context["hypothesis_id"] = state.current_hypothesis.hypothesis_id
    if state.hypothesis_card is not None:
        trace_context["card_hash"] = state.hypothesis_card.card_hash
    return trace_context


_TERMINAL_EVENT_TYPES = frozenset(
    {
        "FAIL_FAST",
        "BUDGET_EXCEEDED",
        "EXTERNAL_RESULT_UNKNOWN",
        "SUBMISSION_RECORDED",
        "RUN_COMPLETED",
        "TERMINAL_SUMMARY",
    }
)


def _terminal_decision(
    state: GraphStateModel,
    bounded_pl: dict[str, Any],
    existing_events: list[dict[str, Any]],
) -> Any:
    """Resolve the decision a terminal event reports: payload, state, then history."""
    terminal_decision = bounded_pl.get("decision")
    if terminal_decision is None and state.research_decision is not None:
        terminal_decision = getattr(
            state.research_decision, "value", state.research_decision
        )
    if terminal_decision is None:
        for previous_event in reversed(existing_events):
            if previous_event.get("event_type") != "DECISION_MADE":
                continue
            previous_payload = previous_event.get("payload", {})
            if isinstance(previous_payload, dict) and previous_payload.get("decision"):
                return previous_payload["decision"]
    return terminal_decision


def _terminal_updates(
    state: GraphStateModel,
    node: str,
    event_type: str,
    bounded_pl: dict[str, Any],
    existing_events: list[dict[str, Any]],
) -> GraphState:
    """Terminal summary and graph status for blocked/failed/completed events."""
    candidate_gate_without_simulation = (
        node == "expression_agent"
        and event_type
        in {
            "GENERATION_BLOCKED",
            "EXPRESSION_GATE_BLOCKED",
            "CARD_PARITY_BLOCKED",
        }
        and not (state.experiments or state.simulation or state.evaluation)
    )
    updates: GraphState = {
        "terminal_summary": make_terminal_summary(
            state,
            terminal_gate=node,
            terminal_reason=str(bounded_pl.get("reason") or event_type),
            candidate_disposition=(
                bounded_pl.get("disposition")
                or ("BLOCKED" if event_type.endswith("_BLOCKED") else None)
            ),
            decision=_terminal_decision(state, bounded_pl, existing_events),
            simulation_attempted=(
                False
                if candidate_gate_without_simulation
                else bounded_pl.get("simulation_attempted")
            ),
            field_gate_status=bounded_pl.get("field_gate_status"),
            simulation_status=bounded_pl.get("simulation_status"),
            evaluation_status=(
                "NOT_ATTEMPTED"
                if candidate_gate_without_simulation
                else bounded_pl.get("evaluation_status")
            ),
            submission_status=(
                bounded_pl.get("submission_status")
                or (
                    "NOT_SUBMITTED"
                    if not state.submission
                    and (state.experiments or state.simulation or state.evaluation)
                    else None
                )
            ),
        ).model_dump(mode="json")
    }
    if event_type.endswith("_BLOCKED") or event_type == "FAIL_FAST":
        updates["graph_status"] = RunStatus.BLOCKED.value
    elif event_type.endswith("_FAILED"):
        updates["graph_status"] = RunStatus.FAILED.value
    elif event_type == "RUN_COMPLETED":
        updates["graph_status"] = RunStatus.COMPLETED.value
    return updates


def _with_event(
    state: GraphStateModel, node: str, event_type: str, **payload: Any
) -> GraphState:
    """Return only changed JSON state fields for LangGraph checkpointing."""

    existing_events = [
        event.model_dump(mode="json") if isinstance(event, AuditEvent) else event
        for event in state.audit_events
    ]
    previous_hash = "GENESIS"
    if existing_events:
        previous_payload = existing_events[-1].get("payload", {})
        if isinstance(previous_payload, dict):
            previous_hash = str(previous_payload.get("event_hash", "GENESIS"))
    bounded_pl = _lineage_payload(state, payload)
    event = _event(state, node, event_type, **bounded_pl)
    event["payload"] = {**bounded_pl, "previous_hash": previous_hash}
    event["payload"]["event_hash"] = _hash_event(
        {**event, "payload": bounded_pl}, previous_hash
    )
    if event_type == "DECISION_MADE":
        _attach_decision_provenance(event, state, node, bounded_pl)
        # Rehash after provenance enrichment so the durable hash covers the
        # complete decision/evidence payload, not only the legacy fields.
        event["payload"]["event_hash"] = _hash_event(event, previous_hash)
    events = bound_list([*existing_events, event], MAX_STATE_AUDIT_EVENTS)
    # Every partial node update must carry forward the persisted run-wide counter.
    # LangGraph merges partial states, but explicit preservation also protects
    # boundaries that validate partial payloads through GraphStateModel defaults.
    result: GraphState = {
        "current_node": node,
        "audit_events": events,
        "simulation_count": state.simulation_count,
        "candidate_id": state.candidate.candidate_id
        if state.candidate is not None
        else getattr(state, "candidate_id", None),
    }
    result["trace_context"] = _event_trace_context(state)
    if (
        event_type.endswith("_BLOCKED")
        or event_type.endswith("_FAILED")
        or event_type in _TERMINAL_EVENT_TYPES
    ):
        result.update(
            _terminal_updates(state, node, event_type, bounded_pl, existing_events)
        )
    if node == "research_decision":
        # The event payload is durable, but Langfuse node summaries read the
        # partial state returned by the node. Mirror the decision provenance
        # there so a trace never shows decision=null reason=null when the
        # audit event contains the actual routing evidence.
        if bounded_pl.get("decision") is not None:
            result["research_decision"] = bounded_pl.get("decision")
        if bounded_pl.get("reason") is not None:
            result["research_decision_reason"] = bounded_pl.get("reason")
    return result


def _load_policy(state: GraphState) -> GraphState:
    current = GraphStateModel.from_state(state)
    policy = current.policy
    result = _with_event(
        current, "load_policy", "POLICY_LOADED", policy_version=policy.version
    )
    terminal_statuses = {
        RunStatus.PAUSED.value,
        RunStatus.BLOCKED.value,
        RunStatus.NEEDS_REVIEW.value,
        RunStatus.FAILED.value,
        RunStatus.RATE_LIMITED.value,
        RunStatus.AUTH_REQUIRED.value,
        RunStatus.UNKNOWN_EXTERNAL_RESULT.value,
        RunStatus.COMPLETED.value,
    }
    status = (
        current.status.value
        if current.status.value in terminal_statuses
        else RunStatus.RUNNING.value
    )
    result.update(
        {
            "policy": policy.model_dump(mode="json"),
            "policy_version": policy.version,
            "status": status,
        }
    )
    return result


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


def _browser_simulate(browser: BrowserAdapter) -> Callable[[GraphState], GraphState]:
    def node(state: GraphState) -> GraphState:
        return _LegacyBrowserSimulateStage(browser).run(state)

    return node


def _route_after_simulation(
    state: GraphState,
) -> Literal["reconcile", "submit_preflight", "end"]:
    current = GraphStateModel.from_state(state)
    if current.simulation is None:
        return "end"
    if current.simulation.status == ExternalOperationStatus.UNKNOWN_EXTERNAL_RESULT:
        return "reconcile"
    if current.simulation.status == ExternalOperationStatus.SUCCEEDED:
        return "submit_preflight"
    return "end"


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


def _route_after_preflight(state: GraphState) -> Literal["browser_submit", "end"]:
    return "browser_submit" if state.get("submission_request") is not None else "end"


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


__all__ = ["build_workflow", "next_iteration_id"]


def build_workflow(
    *,
    browser: BrowserAdapter,
    checkpointer: BaseCheckpointSaver[Any],
    submission_store: SubmissionStore | None = None,
    interrupt_after: list[str] | None = None,
) -> Any:
    """Build the graph with injectable adapters and durable checkpointing."""

    store = submission_store or InMemorySubmissionStore()
    builder: StateGraph[GraphState] = StateGraph(GraphState)
    builder.add_node(
        "load_policy",
        cast(Any, traced_graph_node("load_policy", "span")(_load_policy)),
    )
    # LangGraph's current stubs cannot infer the state type through a node
    # factory, although the runtime contract is the same as the direct nodes.
    builder.add_node(
        "browser_simulate",
        cast(
            Any,
            traced_graph_node("browser_simulate", "agent")(_browser_simulate(browser)),
        ),
    )
    builder.add_node(
        "reconcile",
        cast(Any, traced_graph_node("reconcile", "span")(_reconcile)),
    )
    builder.add_node(
        "submit_preflight",
        cast(Any, traced_graph_node("submit_preflight", "span")(_submit_preflight)),
    )
    builder.add_node(
        "browser_submit",
        cast(
            Any,
            traced_graph_node("browser_submit", "agent")(
                _browser_submit(browser, store)
            ),
        ),
    )
    builder.add_edge(START, "load_policy")
    builder.add_edge("load_policy", "browser_simulate")
    builder.add_conditional_edges(
        "browser_simulate",
        _route_after_simulation,
        {"reconcile": "reconcile", "submit_preflight": "submit_preflight", "end": END},
    )
    builder.add_edge("reconcile", END)
    builder.add_conditional_edges(
        "submit_preflight",
        _route_after_preflight,
        {"browser_submit": "browser_submit", "end": END},
    )
    builder.add_edge("browser_submit", "reconcile")
    return builder.compile(checkpointer=checkpointer, interrupt_after=interrupt_after)
