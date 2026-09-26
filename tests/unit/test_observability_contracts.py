from __future__ import annotations

import pytest

from brain_research.domain.observability import (
    CalibrationMetrics,
    compact_records,
    make_decision_audit,
)


def test_compaction_retains_source_and_lineage():
    summary = compact_records(
        [
            {
                "experiment_id": "e1",
                "lineage": ["c0"],
                "evidence_refs": ["sim-1"],
                "passed": True,
            },
            {"finding_id": "f1", "lineage": ["e1"], "passed": None},
        ],
        summary_id="s1",
    )
    assert summary.source_ids == ("e1", "f1")
    assert summary.lineage_ids == ("c0", "e1")
    assert summary.evidence_ids == ("sim-1",)
    assert summary.outcome_counts == {"passed": 1, "unobserved": 1}


def test_calibration_counters_do_not_claim_without_outcomes():
    metrics = CalibrationMetrics()
    metrics.observe_prediction()
    assert metrics.predictions == 1
    assert metrics.outcomes == 0
    assert metrics.mean_absolute_error is None
    assert metrics.accuracy is None
    assert metrics.as_dict()["calibrated"] is False
    metrics.observe_pair(0.8, 1.0, correct=True)
    assert metrics.paired == 1
    assert metrics.mean_absolute_error == pytest.approx(0.2)


def test_decision_audit_requires_source_and_ids_and_is_complete():
    audit = make_decision_audit(
        node="research_decision",
        decision="PROMOTE",
        evidence_source="evaluation",
        evidence_ids=["e1", "e1", "eval-1"],
    )
    data = audit.as_dict()
    assert data["evidence_source"] == "evaluation"
    assert data["evidence_ids"] == ["e1", "eval-1"]
    assert data["decision_id"]
