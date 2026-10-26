"""Runtime report helpers split from runtime."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from sqlalchemy import (
    select,
)
from sqlalchemy.orm import Session

from brain_research.persistence.models import (
    AuditEventRecord,
    CandidateRecord,
    EvaluationRecord,
    IterationRecord,
    RunRecord,
    SimulationRecord,
    SubmissionOperationRecord,
)

if TYPE_CHECKING:
    from brain_research.persistence.runtime import DomainStateRepository

logger = logging.getLogger(__name__)


class _RunReportBuild:
    """Method-object form of `DomainStateRepository.run_report`: locals become attributes, phases become methods."""

    def __init__(self, owner: "DomainStateRepository") -> None:
        self.owner = owner

    def run(self, run_id: str) -> dict[str, object] | None:
        self.run_id = run_id
        with Session(self.owner.engine) as self.session:
            self.run_record = self.session.get(RunRecord, self.run_id)
            if self.run_record is None:
                return None
            self._query_run_rows()

        self.simulation_successes = sum(
            simulation.status == "SUCCEEDED" for simulation in self.simulations
        )
        self.submission_successes = sum(
            submission.status == "SUCCEEDED" for submission in self.submissions
        )
        self.duplicate_count = len(self.candidate_ids) - len(
            {candidate.fingerprint for candidate in self.candidates}
        )
        return {
            "run_id": self.run_id,
            "status": self.run_record.status,
            "policy_version": self.run_record.policy_version,
            "created_at": self.run_record.created_at.isoformat(),
            "updated_at": self.run_record.updated_at.isoformat(),
            "budget_usage": self.run_record.state_json.get("budget_usage", {}),
            "iterations": len(self.iterations),
            "candidates": len(self.candidates),
            "duplicate_candidates": self.duplicate_count,
            "simulations": {
                "attempts": len(self.simulations),
                "succeeded": self.simulation_successes,
                "success_rate": (
                    self.simulation_successes / len(self.simulations)
                    if self.simulations
                    else 0.0
                ),
            },
            "simulation_results": [
                {
                    "simulation_id": simulation.simulation_id,
                    "candidate_id": simulation.candidate_id,
                    "status": simulation.status,
                    "execution_mode": simulation.execution_mode,
                    "settings": simulation.settings,
                    "metrics": simulation.metrics,
                    "metric_sets": simulation.result_json.get("metric_sets", {}),
                }
                for simulation in self.simulations
            ],
            "evaluations": {
                "total": len(self.evaluations),
                "passed": sum(evaluation.passed for evaluation in self.evaluations),
                "decisions": [
                    {
                        "candidate_id": evaluation.candidate_id,
                        "policy_version": evaluation.policy_version,
                        "passed": evaluation.passed,
                        "scorecard": evaluation.scorecard,
                        "rejection_reasons": evaluation.rejection_reasons,
                    }
                    for evaluation in self.evaluations
                ],
            },
            "submissions": {
                "attempts": len(self.submissions),
                "succeeded": self.submission_successes,
                "success_rate": (
                    self.submission_successes / len(self.submissions)
                    if self.submissions
                    else 0.0
                ),
            },
            "audit_events": len(self.audit_count),
        }

    def _query_run_rows(self) -> None:
        """Query the run's iterations, candidates, simulations, evaluations and submissions."""
        self.iterations = list(
            self.session.execute(
                select(IterationRecord).where(IterationRecord.run_id == self.run_id)
            ).scalars()
        )
        self.candidates = list(
            self.session.execute(
                select(CandidateRecord).where(CandidateRecord.run_id == self.run_id)
            ).scalars()
        )
        self.candidate_ids = [candidate.candidate_id for candidate in self.candidates]
        self.simulations = (
            list(
                self.session.execute(
                    select(SimulationRecord)
                    .join(
                        CandidateRecord,
                        SimulationRecord.candidate_id == CandidateRecord.candidate_id,
                    )
                    .where(CandidateRecord.run_id == self.run_id)
                ).scalars()
            )
            if self.candidate_ids
            else []
        )
        self.evaluations = (
            list(
                self.session.execute(
                    select(EvaluationRecord)
                    .join(
                        CandidateRecord,
                        EvaluationRecord.candidate_id == CandidateRecord.candidate_id,
                    )
                    .where(CandidateRecord.run_id == self.run_id)
                ).scalars()
            )
            if self.candidate_ids
            else []
        )
        self.submissions = (
            list(
                self.session.execute(
                    select(SubmissionOperationRecord)
                    .join(
                        CandidateRecord,
                        SubmissionOperationRecord.candidate_id
                        == CandidateRecord.candidate_id,
                    )
                    .where(CandidateRecord.run_id == self.run_id)
                ).scalars()
            )
            if self.candidate_ids
            else []
        )
        self.audit_count = self.session.execute(
            select(AuditEventRecord.event_id).where(
                AuditEventRecord.run_id == self.run_id
            )
        ).all()
