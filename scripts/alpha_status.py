#!/usr/bin/env python3
"""CLI script to inspect local database alpha candidates, simulations, evaluations, and submissions."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

# Ensure src is on Python path
repo_root = Path(__file__).resolve().parent.parent
if str(repo_root / "src") not in sys.path:
    sys.path.insert(0, str(repo_root / "src"))

from sqlalchemy import select  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from brain_research.config import load_settings  # noqa: E402
from brain_research.persistence.models import (  # noqa: E402
    CandidateRecord,
    EvaluationRecord,
    SimulationRecord,
    SubmissionOperationRecord,
)
from brain_research.persistence.runtime import create_runtime_engine  # noqa: E402


def fetch_alpha_statuses(
    *,
    status: str | None = None,
    run_id: str | None = None,
    limit: int = 50,
) -> list[dict[str, Any]]:
    """Query candidates joined with simulations, evaluations, and submission operations.

    Args:
        status: Optional candidate status filter.
        run_id: Optional research run ID filter.
        limit: Max candidates to return.

    Returns:
        List of dicts representing joined candidate state.
    """
    settings = load_settings()
    engine = create_runtime_engine(settings)

    with Session(engine) as session:
        stmt = (
            select(
                CandidateRecord,
                SimulationRecord,
                EvaluationRecord,
                SubmissionOperationRecord,
            )
            .outerjoin(
                SimulationRecord,
                CandidateRecord.candidate_id == SimulationRecord.candidate_id,
            )
            .outerjoin(
                EvaluationRecord,
                CandidateRecord.candidate_id == EvaluationRecord.candidate_id,
            )
            .outerjoin(
                SubmissionOperationRecord,
                CandidateRecord.candidate_id == SubmissionOperationRecord.candidate_id,
            )
        )

        if status:
            stmt = stmt.where(CandidateRecord.status.ilike(status.strip()))
        if run_id:
            stmt = stmt.where(CandidateRecord.run_id == run_id.strip())

        stmt = stmt.order_by(CandidateRecord.created_at.desc()).limit(limit)

        results: list[dict[str, Any]] = []
        for cand, sim, ev, sub in session.execute(stmt).all():
            cand_dict: dict[str, Any] = {
                "candidate_id": cand.candidate_id,
                "run_id": cand.run_id,
                "iteration_id": cand.iteration_id,
                "expression": cand.expression,
                "fingerprint": cand.fingerprint,
                "status": cand.status,
                "created_at": cand.created_at.isoformat() if cand.created_at else None,
                "simulation": None,
                "evaluation": None,
                "submission": None,
            }

            if sim:
                cand_dict["simulation"] = {
                    "simulation_id": sim.simulation_id,
                    "execution_mode": sim.execution_mode,
                    "status": sim.status,
                    "metrics": sim.metrics or {},
                    "observed_at": sim.observed_at.isoformat() if sim.observed_at else None,
                }

            if ev:
                cand_dict["evaluation"] = {
                    "evaluation_id": ev.evaluation_id,
                    "policy_version": ev.policy_version,
                    "passed": ev.passed,
                    "scorecard": ev.scorecard or {},
                    "rejection_reasons": ev.rejection_reasons or [],
                    "created_at": ev.created_at.isoformat() if ev.created_at else None,
                }

            if sub:
                cand_dict["submission"] = {
                    "operation_key": sub.operation_key,
                    "status": sub.status,
                    "external_id": sub.external_id,
                    "alpha_id": sub.alpha_id,
                    "stage": sub.stage,
                    "date_submitted": sub.date_submitted.isoformat() if sub.date_submitted else None,
                    "sharpe": sub.sharpe,
                    "fitness": sub.fitness,
                    "turnover": sub.turnover,
                    "returns": sub.returns,
                    "created_at": sub.created_at.isoformat() if sub.created_at else None,
                }

            results.append(cand_dict)

        return results


def print_alpha_statuses(records: list[dict[str, Any]]) -> None:
    """Print human-readable summary of candidate statuses."""
    if not records:
        print("No matching candidate alphas found in database.")
        return

    status_counts: dict[str, int] = {}
    for r in records:
        st = r.get("status", "UNKNOWN")
        status_counts[st] = status_counts.get(st, 0) + 1

    counts_str = ", ".join(f"{k}: {v}" for k, v in sorted(status_counts.items()))

    print("=" * 80)
    print(f"LOCAL DATABASE ALPHA INSPECTOR (Total: {len(records)})")
    print(f"Status Summary: {counts_str}")
    print("=" * 80)

    for i, r in enumerate(records, 1):
        cand_id = r.get("candidate_id", "N/A")
        run_id = r.get("run_id", "N/A")
        iter_id = r.get("iteration_id", "N/A")
        status = r.get("status", "N/A")
        created_at = r.get("created_at", "N/A")
        expr = r.get("expression", "")
        expr_preview = expr if len(expr) <= 70 else expr[:67] + "..."

        print(f"[{i}] Candidate: {cand_id} | Status: {status}")
        print(f"    Run ID: {run_id} | Iteration: {iter_id} | Created: {created_at}")
        print(f"    Expression: {expr_preview}")

        sim = r.get("simulation")
        if sim:
            metrics = sim.get("metrics") or {}
            sh = metrics.get("sharpe")
            fit = metrics.get("fitness")
            to = metrics.get("turnover")
            sh_str = f"{sh:.2f}" if isinstance(sh, (int, float)) else "N/A"
            fit_str = f"{fit:.2f}" if isinstance(fit, (int, float)) else "N/A"
            to_str = f"{to * 100:.2f}%" if isinstance(to, (int, float)) else "N/A"
            print(f"    Simulation: Mode={sim.get('execution_mode')} | Status={sim.get('status')} | Sharpe={sh_str} | Fitness={fit_str} | Turnover={to_str}")

        ev = r.get("evaluation")
        if ev:
            passed = ev.get("passed")
            pass_str = "PASSED" if passed else "REJECTED"
            rejections = ev.get("rejection_reasons") or []
            rej_str = f" (Reasons: {', '.join(rejections)})" if rejections else ""
            print(f"    Evaluation: Decision={pass_str} | Policy={ev.get('policy_version')}{rej_str}")

        sub = r.get("submission")
        if sub:
            print(f"    Submission: OpStatus={sub.get('status')} | AlphaID={sub.get('alpha_id')} | Stage={sub.get('stage')} | Submitted={sub.get('date_submitted')}")

        print("-" * 80)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Inspect candidate alphas, simulations, evaluations, and submission operations in local DB."
    )
    parser.add_argument(
        "--status",
        type=str,
        default=None,
        help="Filter candidates by status (e.g. STATIC_VALID, EVALUATED, BLOCKED, SIMULATED, SUBMITTED).",
    )
    parser.add_argument(
        "--run-id",
        type=str,
        default=None,
        help="Filter candidates by research run ID.",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=50,
        help="Maximum candidates to return (default: 50).",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Output raw JSON array instead of human-readable text.",
    )

    args = parser.parse_args()

    if args.limit <= 0:
        print(f"Error: limit must be a positive integer, got {args.limit}", file=sys.stderr)
        return 1

    try:
        records = fetch_alpha_statuses(
            status=args.status,
            run_id=args.run_id,
            limit=args.limit,
        )
    except Exception as exc:
        print(f"Error querying alpha status: {exc}", file=sys.stderr)
        return 1

    if args.json:
        print(json.dumps(records, indent=2, default=str))
    else:
        print_alpha_statuses(records)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
