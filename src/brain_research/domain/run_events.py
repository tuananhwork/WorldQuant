"""Events: _event, _hash_event, _lineage_payload, _attach_decision_provenance and related definitions."""

from __future__ import annotations

import hashlib
import json
import logging
import uuid
from collections.abc import Callable
from datetime import datetime
from typing import Any

from brain_research.domain.models_core import (
    AuditEvent,
    RunStatus,
    utc_now,
)
from brain_research.domain.observability import make_decision_audit
from brain_research.domain.run_state import (
    MAX_STATE_AUDIT_EVENTS,
    GraphState,
    GraphStateModel,
    bound_list,
    bound_payload,
    make_terminal_summary,
)

logger = logging.getLogger(__name__)

PROGRESS_LOGGER_NAME = "brain_research.progress"
progress_logger = logging.getLogger(PROGRESS_LOGGER_NAME)
# Payload keys that explain an outcome; everything else (hashes, field lists) stays in the audit DB.
_PROGRESS_KEYS = (
    "reason",
    "error_code",
    "status",
    "hypothesis_status",
    "action",
    "decision",
    "field_gate_status",
    "rejected_count",
    "rejection_reasons",
    "alpha_id",
    "sharpe",
    "fitness",
    "turnover",
    "self_correlation",
    "self_correlation_limit",
    "self_correlation_status",
    "self_correlation_source",
    "sibling_support",
)
_PROGRESS_VALUE_LIMIT = 120
_PROGRESS_LINE_LIMIT = 400


def format_progress_line(
    run_id: str,
    node: str,
    event_type: str,
    payload: dict[str, Any],
    elapsed_seconds: float | None = None,
) -> str:
    """One bounded, human-readable line describing a node event (no hashes or field lists)."""
    parts = [f"[{run_id[:12]}]", node, event_type]
    if elapsed_seconds is not None:
        parts.append(f"+{elapsed_seconds:.0f}s")
    if payload.get("passed") is True:
        parts.append("passed=True")
    for key in _PROGRESS_KEYS:
        value = payload.get(key)
        if value in (None, "", [], {}):
            continue
        text = json.dumps(value) if isinstance(value, (dict, list)) else str(value)
        parts.append(f"{key}={text[:_PROGRESS_VALUE_LIMIT]}")
    return " ".join(parts).replace("\n", " ")[:_PROGRESS_LINE_LIMIT]


def _seconds_since(previous_iso: Any, current_iso: str) -> float | None:
    """Elapsed seconds between two ISO timestamps, or None when unparsable."""
    try:
        return (
            datetime.fromisoformat(current_iso)
            - datetime.fromisoformat(str(previous_iso))
        ).total_seconds()
    except ValueError:
        return None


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


_active_trace_context_provider: Callable[[], dict[str, str] | None] | None = None


def register_active_trace_context_provider(
    provider: Callable[[], dict[str, str] | None],
) -> None:
    """Let the observability layer expose the active trace context to event builders."""
    global _active_trace_context_provider
    _active_trace_context_provider = provider


def _event_trace_context(state: GraphStateModel) -> dict[str, Any]:
    """Merge the active trace context with the hypothesis/card identity."""
    trace_context = dict(state.trace_context or {})
    if not trace_context or "trace_id" not in trace_context:
        if _active_trace_context_provider is not None:
            try:
                act_ctx = _active_trace_context_provider()
            except Exception:
                logger.warning("Active trace context lookup failed", exc_info=True)
                act_ctx = None
            if act_ctx:
                trace_context.update(act_ctx)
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
    if progress_logger.isEnabledFor(logging.INFO):
        progress_logger.info(
            format_progress_line(
                state.run_id,
                node,
                event_type,
                bounded_pl,
                _seconds_since(
                    existing_events[-1].get("occurred_at"), event["occurred_at"]
                )
                if existing_events
                else None,
            )
        )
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
