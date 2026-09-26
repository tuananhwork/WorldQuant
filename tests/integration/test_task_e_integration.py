from __future__ import annotations

import json

from brain_research.domain.observability import (
    CalibrationMetrics,
    compact_records,
    make_decision_audit,
)
from brain_research.graph.state import GraphStateModel, initial_state
from brain_research.graph.workflow import _with_event
from brain_research.persistence.runtime import DomainStateRepository, initialize_engine


def test_graph_decision_audit_contains_evidence_and_hashes_complete_payload():
    state = initial_state(run_id="integration-audit")
    model = GraphStateModel.from_state(state)
    update = _with_event(
        model,
        "research_decision",
        "DECISION_MADE",
        decision="PROMOTE",
        evidence_source="evaluation",
        evidence_ids=["eval-1", "sim-1"],
    )
    event = update["audit_events"][-1]
    payload = event["payload"]
    assert payload["evidence_source"] == "evaluation"
    assert payload["evidence_ids"] == ["eval-1", "sim-1"]
    assert payload["evidence_complete"] is True
    assert payload["event_hash"]
    assert payload["previous_hash"] == "GENESIS"


def test_compaction_keeps_evidence_and_unpaired_calibration_unclaimed():
    summary = compact_records(
        [
            {
                "experiment_id": "exp-1",
                "lineage": ["cand-1"],
                "evidence_refs": ["sim-1"],
                "passed": None,
            }
        ],
        summary_id="summary-integration",
    )
    assert summary.source_ids == ("exp-1",)
    assert summary.lineage_ids == ("cand-1",)
    assert summary.evidence_ids == ("sim-1",)
    metrics = CalibrationMetrics()
    metrics.observe_prediction()
    assert metrics.as_dict()["calibrated"] is False
    assert metrics.mean_absolute_error is None


def test_workflow_calls_decision_audit_helper(monkeypatch):
    calls = []
    original = make_decision_audit

    def recording_helper(**kwargs):
        calls.append(kwargs)
        return original(**kwargs)

    import brain_research.graph.workflow as workflow

    monkeypatch.setattr(workflow, "make_decision_audit", recording_helper)
    model = GraphStateModel.from_state(initial_state(run_id="callsite-audit"))
    _with_event(
        model,
        "research_decision",
        "DECISION_MADE",
        decision="CONTINUE",
        evidence_ids=["exp-1"],
        evidence_source="evaluation",
    )
    assert calls and calls[0]["evidence_source"] == "evaluation"


def test_prediction_outcome_helper_only_pairs_complete_observation():
    metrics = CalibrationMetrics()
    metrics.observe_prediction_outcome(0.7, None)
    assert metrics.paired == 0
    metrics.observe_prediction_outcome(0.7, 1.0)
    assert metrics.paired == 1
    assert metrics.as_dict()["calibrated"] is None


def test_domain_repository_compact_memory_sqlite_roundtrip(tmp_path):
    engine = initialize_engine(f"sqlite:///{tmp_path / 'task-e.db'}")
    repository = DomainStateRepository(engine)
    run_id = "roundtrip-run"
    state = GraphStateModel.from_state(initial_state(run_id=run_id))
    repository.save_state(
        run_id=run_id,
        iteration_id=state.iteration_id,
        policy_version=state.policy.version,
        status=state.status,
        state=state.to_state(),
    )
    repository.save_candidate(
        run_id=run_id, iteration_id=state.iteration_id, candidate=state.candidate
    )
    repository.save_experiment(
        run_id=run_id,
        experiment_id="exp-roundtrip",
        hypothesis_id="hyp-roundtrip",
        candidate_id=state.candidate.candidate_id,
        experiment_type="INITIAL_ALPHA",
        metrics={"sharpe": 1.2},
        rejection_reasons=[],
        parent_experiment_id="exp-parent",
    )
    summary_id = repository.compact_memory(
        run_id=run_id, summary_id="summary-roundtrip"
    )
    snapshot = repository.load_latest_memory_snapshot(run_id=run_id)
    assert summary_id == "summary-roundtrip"
    assert snapshot is not None
    payload = snapshot["patterns_json"][0]
    assert payload["source_ids"] == ["exp-roundtrip"]
    assert "exp-parent" in payload["lineage_ids"]
    assert payload["evidence_ids"] == []
    with engine.connect() as connection:
        assert (
            connection.exec_driver_sql("SELECT COUNT(*) FROM experiments").scalar_one()
            == 1
        )


def test_domain_repository_persists_decision_evidence_audit_sqlite(tmp_path):
    engine = initialize_engine(f"sqlite:///{tmp_path / 'audit.db'}")
    repository = DomainStateRepository(engine)
    run_id = "audit-roundtrip"
    model = GraphStateModel.from_state(initial_state(run_id=run_id))
    repository.save_state(
        run_id=run_id,
        iteration_id=model.iteration_id,
        policy_version=model.policy.version,
        status=model.status,
        state=model.to_state(),
    )
    update = _with_event(
        model,
        "research_decision",
        "DECISION_MADE",
        decision="CONTINUE_HYPOTHESIS",
        evidence_source="evaluation",
        evidence_ids=["evaluation-1", "simulation-1"],
    )
    updated = GraphStateModel.from_state({**model.to_state(), **update})
    repository.append_audit(updated.audit_events)
    with engine.connect() as connection:
        row = connection.exec_driver_sql(
            "SELECT payload FROM audit_events WHERE run_id = ?", (run_id,)
        ).first()
    assert row is not None
    payload = json.loads(row[0]) if isinstance(row[0], str) else row[0]
    assert payload["evidence_source"] == "evaluation"
    assert payload["evidence_ids"] == ["evaluation-1", "simulation-1"]
    assert payload["evidence_complete"] is True
    assert payload["decision_audit_id"]
