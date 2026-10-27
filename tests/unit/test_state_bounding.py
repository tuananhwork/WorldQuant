"""Tests for GraphState checkpoint bloat mitigation and bounded state summaries."""

from __future__ import annotations

import json

from brain_research.domain.models import AlphaCandidate, CandidateExperiment
from brain_research.domain.models_core import AuditEvent
from brain_research.domain.models_research import ResearchFinding, ResearchHypothesis
from brain_research.domain.run_events import _with_event
from brain_research.domain.run_state import (
    MAX_PAYLOAD_LIST_ITEMS,
    MAX_PAYLOAD_STR_LEN,
    MAX_STATE_AUDIT_EVENTS,
    MAX_STATE_ERRORS,
    MAX_STATE_EXPERIMENTS,
    MAX_STATE_FINDINGS,
    MAX_STATE_HYPOTHESES,
    GraphStateModel,
    bound_errors,
    bound_list,
    bound_payload,
)
from brain_research.graph.nodes.research_nodes import _research_manager


def test_bound_list_utility():
    items = list(range(100))
    bounded = bound_list(items, 20)
    assert len(bounded) == 20
    assert bounded == list(range(80, 100))


def test_audit_event_hash_chain_persists_when_bounded():
    state = GraphStateModel(run_id="run-bounded-audit")
    current_state = state

    # Add 120 audit events (more than MAX_STATE_AUDIT_EVENTS = 50)
    all_events: list[dict] = []
    for i in range(120):
        update = _with_event(current_state, f"node_{i}", f"EVENT_{i}", step=i)
        events = update["audit_events"]
        all_events.append(events[-1])
        merged = {**current_state.to_state(), **update}
        current_state = GraphStateModel.from_state(merged)

    # In-state audit events should be capped at MAX_STATE_AUDIT_EVENTS (50)
    assert len(current_state.audit_events) == MAX_STATE_AUDIT_EVENTS
    assert current_state.audit_events[-1].payload["step"] == 119

    # Verify cryptographic hash chain across all generated events
    for idx in range(1, len(all_events)):
        prev_hash = all_events[idx - 1]["payload"]["event_hash"]
        curr_prev_hash = all_events[idx]["payload"]["previous_hash"]
        assert curr_prev_hash == prev_hash, f"Hash chain broken at index {idx}"


def test_graph_state_model_to_state_clamps_list_sizes():
    # Build oversized state model
    experiments = [
        CandidateExperiment(
            candidate=AlphaCandidate(
                candidate_id=f"cand-{i}",
                expression="rank(close)",
                fingerprint=f"fp-{i}",
            ),
            experiment_id=f"exp-{i}",
        )
        for i in range(50)
    ]
    hypotheses = [
        ResearchHypothesis(hypothesis_id=f"hyp-{i}", statement=f"Hypothesis {i}")
        for i in range(40)
    ]
    findings = [
        ResearchFinding(
            finding_id=f"find-{i}",
            hypothesis_id=f"hyp-{i}",
            conclusion=f"Finding {i}",
        )
        for i in range(35)
    ]
    errors = [f"Error {i}" for i in range(45)]
    events = [
        AuditEvent(
            event_id=f"evt-{i}",
            run_id="run-test",
            node="node",
            event_type="TYPE",
            payload={"event_hash": f"hash-{i}"},
        )
        for i in range(100)
    ]

    large_model = GraphStateModel(
        run_id="run-oversized",
        experiments=experiments,
        hypotheses=hypotheses,
        findings=findings,
        errors=errors,
        audit_events=events,
    )

    state = large_model.to_state()

    assert len(state["experiments"]) == MAX_STATE_EXPERIMENTS
    assert len(state["hypotheses"]) == MAX_STATE_HYPOTHESES
    assert len(state["findings"]) == MAX_STATE_FINDINGS
    assert len(state["errors"]) == MAX_STATE_ERRORS
    assert len(state["audit_events"]) == MAX_STATE_AUDIT_EVENTS

    # Assert serialized state size remains bounded and under 55 KB
    serialized = json.dumps(state)
    size_kb = len(serialized.encode("utf-8")) / 1024
    msg = f"GraphState checkpoint size {size_kb:.2f} KB exceeds 55 KB bound"
    assert size_kb < 55, msg


def test_research_manager_budget_preserved_when_state_experiments_bounded():
    # Memory has 30 experiments recorded, state has 20 (bounded)
    memory_exps = [
        CandidateExperiment(
            candidate=AlphaCandidate(
                candidate_id=f"cand-{i}",
                expression="rank(close)",
                fingerprint=f"fp-{i}",
            ),
            experiment_id=f"exp-{i}",
        ).model_dump(mode="json")
        for i in range(30)
    ]
    state_exps = [
        CandidateExperiment(
            candidate=AlphaCandidate(
                candidate_id=f"cand-{i}",
                expression="rank(close)",
                fingerprint=f"fp-{i}",
            ),
            experiment_id=f"exp-{i}",
        )
        for i in range(10, 30)  # 20 items
    ]

    state = GraphStateModel(
        run_id="run-budget-test",
        experiments=state_exps,
        research_memory={"experiments": memory_exps},
    )

    node_fn = _research_manager()
    res = node_fn(state.to_state())

    budget = res.get("research_budget")
    assert budget is not None
    # experiments_consumed should accurately reflect 30, not 20
    assert budget["experiments_consumed"] == 30


def test_bound_errors_deduplicates_and_clamps():
    raw_errors = ["err_a", "err_a", "err_b", "err_a", "err_c"]
    bounded = bound_errors(raw_errors)
    assert bounded == ["err_a", "err_b", "err_c"]

    oversized = [f"err_{i}" for i in range(30)] + ["err_repeat", "err_repeat"]
    bounded_over = bound_errors(oversized)
    assert len(bounded_over) == MAX_STATE_ERRORS
    assert bounded_over.count("err_repeat") == 1
    assert bounded_over[-1] == "err_repeat"


def test_bound_payload_utility():
    long_str = "x" * 2000
    long_list = [f"item_{i}" for i in range(30)] + ["dup", "dup"]
    payload = {
        "text": long_str,
        "items": long_list,
        "nested": {"sub_text": long_str, "sub_list": ["a", "a", "b"]},
    }
    bounded = bound_payload(payload)
    assert bounded["text"].endswith("...[truncated]")
    assert len(bounded["text"]) == MAX_PAYLOAD_STR_LEN + len("...[truncated]")
    assert len(bounded["items"]) == MAX_PAYLOAD_LIST_ITEMS
    assert bounded["items"].count("dup") == 1
    assert bounded["nested"]["sub_list"] == ["a", "b"]


def test_audit_event_payload_is_bounded_and_non_redundant():
    state = GraphStateModel(run_id="run-payload-test")
    huge_str = "z" * 3000
    dup_list = ["r1", "r1", "r2", "r1"]
    update = _with_event(
        state, "node_a", "EVENT_TEST", huge_text=huge_str, reasons=dup_list
    )
    event = update["audit_events"][-1]
    pl = event["payload"]
    assert pl["huge_text"].endswith("...[truncated]")
    assert pl["reasons"] == ["r1", "r2"]
    assert "event_hash" in pl
    assert "previous_hash" in pl


def test_graph_state_model_to_state_deduplicates_errors():
    model = GraphStateModel(
        run_id="run-err-test", errors=["err1", "err1", "err2", "err2", "err1"]
    )
    state = model.to_state()
    assert state["errors"] == ["err1", "err2"]
