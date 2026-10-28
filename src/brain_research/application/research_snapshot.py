"""Portable snapshot of research results so they survive loss of the git-ignored database.

Rows are joined per simulation (candidate expression, simulation settings and metrics, evaluation
verdict). Raw platform payloads, PnL series, run state and credentials are never exported.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from brain_research.persistence.models import (
    CandidateRecord,
    EvaluationRecord,
    SimulationRecord,
    SubmissionOperationRecord,
)


def build_research_snapshot(engine: Engine) -> dict[str, Any]:
    """Collect every candidate with its simulation, evaluation and harvested alphas."""
    with Session(engine) as session:
        candidates = {
            cand.candidate_id: cand
            for cand in session.scalars(
                select(CandidateRecord).order_by(CandidateRecord.created_at)
            )
        }
        evaluations = {
            ev.candidate_id: ev
            for ev in session.scalars(
                select(EvaluationRecord).order_by(EvaluationRecord.created_at)
            )
        }
        rows: list[dict[str, Any]] = []
        simulated_ids: set[str] = set()
        # Optimizer variants are simulated without a candidates row, so drive from simulations.
        for sim in session.scalars(
            select(SimulationRecord).order_by(SimulationRecord.observed_at)
        ):
            simulated_ids.add(sim.candidate_id)
            rows.append(
                _row(
                    sim.candidate_id,
                    candidates.get(sim.candidate_id),
                    sim,
                    evaluations.get(sim.candidate_id),
                )
            )
        rows.extend(
            _row(cid, cand, None, evaluations.get(cid))
            for cid, cand in candidates.items()
            if cid not in simulated_ids
        )
        harvested = [
            _harvested_row(sub)
            for sub in session.scalars(
                select(SubmissionOperationRecord).order_by(
                    SubmissionOperationRecord.created_at
                )
            )
        ]
    return {
        "generated_at": datetime.now(UTC).isoformat(),
        "totals": {
            "candidates": len({r["candidate_id"] for r in rows}),
            "simulated": sum(1 for r in rows if r["simulation_status"] is not None),
            "evaluated": len(evaluations),
            "passed": sum(1 for ev in evaluations.values() if ev.passed),
            "harvested": len(harvested),
        },
        "candidates": rows,
        "harvested": harvested,
    }


def _row(
    candidate_id: str,
    cand: CandidateRecord | None,
    sim: SimulationRecord | None,
    evaluation: EvaluationRecord | None,
) -> dict[str, Any]:
    expression = cand.expression if cand is not None else None
    if expression is None and sim is not None:
        expression = sim.result_json.get("expression")
    lineage = list(cand.lineage) if cand is not None else []
    return {
        "candidate_id": candidate_id,
        "run_id": cand.run_id if cand is not None else None,
        "hypothesis_id": lineage[1] if len(lineage) > 1 else None,
        "created_at": cand.created_at.isoformat() if cand is not None else None,
        "expression": expression,
        "simulation_status": sim.status if sim is not None else None,
        "settings": dict(sim.settings) if sim is not None else {},
        "metrics": dict(sim.metrics) if sim is not None else {},
        "passed": evaluation.passed if evaluation is not None else None,
        "self_correlation": evaluation.scorecard.get("self_correlation")
        if evaluation is not None
        else None,
        "rejection_reasons": list(evaluation.rejection_reasons)
        if evaluation is not None
        else [],
    }


def _harvested_row(sub: SubmissionOperationRecord) -> dict[str, Any]:
    return {
        "alpha_id": sub.alpha_id,
        "candidate_id": sub.candidate_id,
        "stage": sub.stage,
        "status": sub.status,
        "date_submitted": sub.date_submitted.isoformat()
        if sub.date_submitted
        else None,
        "expression": sub.expression,
        "sharpe": sub.sharpe,
        "fitness": sub.fitness,
        "turnover": sub.turnover,
        "returns": sub.returns,
        "self_correlation": sub.self_correlation,
        "checks": list(sub.checks_json),
        "settings": dict(sub.settings_json),
    }
