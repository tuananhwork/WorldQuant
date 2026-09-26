"""Additive contracts for durable summaries, calibration, and decision audits."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timezone
from hashlib import sha256
from typing import Any, Iterable


def _now() -> datetime:
    return datetime.now(timezone.utc)


@dataclass(frozen=True)
class DurableSummary:
    """A compact summary that retains every source and lineage identifier."""

    summary_id: str
    source_ids: tuple[str, ...]
    lineage_ids: tuple[str, ...]
    evidence_ids: tuple[str, ...]
    counts: dict[str, int]
    outcome_counts: dict[str, int]
    created_at: datetime = field(default_factory=_now)


def compact_records(records: Iterable[Any], *, summary_id: str) -> DurableSummary:
    """Summarize records without deleting, merging, or inventing observations."""
    source: list[str] = []
    lineage: list[str] = []
    evidence: list[str] = []
    counts: Counter[str] = Counter()
    outcomes: Counter[str] = Counter()
    for record in records:
        kind = type(record).__name__
        counts[kind] += 1
        data = record if isinstance(record, dict) else getattr(record, "__dict__", {})
        for key in (
            "id",
            "experiment_id",
            "finding_id",
            "hypothesis_id",
            "candidate_id",
        ):
            value = data.get(key) if isinstance(data, dict) else None
            if value:
                source.append(str(value))
                break
        values = (
            data.get("lineage", [])
            if isinstance(data, dict)
            else getattr(record, "lineage", [])
        )
        lineage.extend(str(value) for value in (values or []))
        parent = (
            data.get("parent_experiment_id")
            if isinstance(data, dict)
            else getattr(record, "parent_experiment_id", None)
        )
        if parent:
            lineage.append(str(parent))
        refs = (
            data.get("evidence_refs", data.get("evidence_ids", []))
            if isinstance(data, dict)
            else getattr(record, "evidence_refs", [])
        )
        evidence.extend(str(value) for value in (refs or []))
        passed = (
            data.get("passed")
            if isinstance(data, dict)
            else getattr(record, "passed", None)
        )
        outcomes[
            "passed"
            if passed is True
            else "failed"
            if passed is False
            else "unobserved"
        ] += 1
    return DurableSummary(
        summary_id,
        tuple(dict.fromkeys(source)),
        tuple(dict.fromkeys(lineage)),
        tuple(dict.fromkeys(evidence)),
        dict(counts),
        dict(outcomes),
    )


@dataclass
class CalibrationMetrics:
    """Counters for prediction/outcome pairing; no outcome means no calibration claim."""

    predictions: int = 0
    outcomes: int = 0
    paired: int = 0
    correct: int = 0
    absolute_error_sum: float = 0.0

    def observe_prediction(self) -> None:
        self.predictions += 1

    def observe_outcome(self) -> None:
        self.outcomes += 1

    def observe_pair(
        self, predicted: float, outcome: float, *, correct: bool | None = None
    ) -> None:
        self.predictions += 1
        self.outcomes += 1
        self.paired += 1
        self.absolute_error_sum += abs(float(predicted) - float(outcome))
        if correct is not None and correct:
            self.correct += 1

    @property
    def mean_absolute_error(self) -> float | None:
        return self.absolute_error_sum / self.paired if self.paired else None

    @property
    def accuracy(self) -> float | None:
        return self.correct / self.paired if self.paired else None

    def as_dict(self) -> dict[str, Any]:
        return {
            "predictions": self.predictions,
            "outcomes": self.outcomes,
            "paired": self.paired,
            "correct": self.correct,
            "mean_absolute_error": self.mean_absolute_error,
            "accuracy": self.accuracy,
            "calibrated": False if not self.paired else None,
        }

    def observe_prediction_outcome(
        self, prediction: float | None, outcome: float | None
    ) -> None:
        """Record whichever observable side exists; pair only when both exist."""
        if prediction is not None and outcome is not None:
            self.observe_pair(prediction, outcome)
        elif prediction is not None:
            self.observe_prediction()
        elif outcome is not None:
            self.observe_outcome()


@dataclass(frozen=True)
class DecisionAudit:
    """Complete, source-addressable record of a graph transition decision."""

    decision_id: str
    node: str
    decision: str
    evidence_source: str
    evidence_ids: tuple[str, ...]
    parent_decision_id: str | None = None
    outcome: str | None = None
    occurred_at: datetime = field(default_factory=_now)

    def as_dict(self) -> dict[str, Any]:
        return {
            "decision_id": self.decision_id,
            "node": self.node,
            "decision": self.decision,
            "evidence_source": self.evidence_source,
            "evidence_ids": list(self.evidence_ids),
            "parent_decision_id": self.parent_decision_id,
            "outcome": self.outcome,
            "occurred_at": self.occurred_at.isoformat(),
        }


def make_decision_audit(
    *,
    node: str,
    decision: str,
    evidence_source: str,
    evidence_ids: Iterable[str],
    parent_decision_id: str | None = None,
    outcome: str | None = None,
) -> DecisionAudit:
    ids = tuple(dict.fromkeys(str(value) for value in evidence_ids if str(value)))
    if not node or not decision or not evidence_source or not ids:
        raise ValueError(
            "decision audit requires node, decision, evidence_source, and evidence_ids"
        )
    raw = "|".join((node, decision, evidence_source, *ids, parent_decision_id or ""))
    return DecisionAudit(
        sha256(raw.encode()).hexdigest(),
        node,
        decision,
        evidence_source,
        ids,
        parent_decision_id,
        outcome,
    )


__all__ = [
    "CalibrationMetrics",
    "DecisionAudit",
    "DurableSummary",
    "compact_records",
    "make_decision_audit",
]
