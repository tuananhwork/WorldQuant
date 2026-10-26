"""API routes: memory."""

from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from brain_research.api_routes.deps import get_settings
from brain_research.config import Settings
from brain_research.persistence.models import (
    CandidateRecord,
    ResearchFindingRecord,
    SimulationRecord,
)
from brain_research.persistence.runtime import (
    create_runtime_engine,
)

logger = logging.getLogger(__name__)

router = APIRouter()


@router.get("/api/memory/findings")
def get_findings(
    limit: int = 50,
    query: str | None = None,
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    engine = create_runtime_engine(settings)
    try:
        with Session(engine) as session:
            records = list(
                session.execute(
                    select(ResearchFindingRecord)
                    .order_by(ResearchFindingRecord.created_at.desc())
                    .limit(limit)
                ).scalars()
            )
            findings = []
            for r in records:
                fj = r.finding_json if isinstance(r.finding_json, dict) else {}
                created_str = (
                    r.created_at.isoformat()
                    if hasattr(r.created_at, "isoformat")
                    else str(r.created_at)
                )
                findings.append(
                    {
                        "finding_id": r.finding_id,
                        "run_id": r.run_id,
                        "hypothesis_id": r.hypothesis_id,
                        "observation": fj.get("observation", r.conclusion),
                        "conclusion": r.conclusion,
                        "confidence": r.confidence,
                        "evidence_summary": r.evidence_summary,
                        "recommendation": fj.get(
                            "recommendation",
                            "Apply smoothing filter to reduce turnover",
                        ),
                        "created_at": created_str,
                    }
                )
            return {
                "total": len(findings),
                "total_findings": len(findings),
                "findings": findings,
            }
    finally:
        engine.dispose()


def _top_alpha_pairs(session: Session, limit: int = 6) -> tuple[int, list[Any]]:
    """Total candidate count and the top ``limit`` (candidate, metrics) pairs by Sharpe."""
    simulations_map = {
        s.candidate_id: s
        for s in session.execute(
            select(SimulationRecord).where(SimulationRecord.status == "SUCCEEDED")
        ).scalars()
    }
    all_candidates = list(
        session.execute(
            select(CandidateRecord).order_by(CandidateRecord.created_at.desc())
        ).scalars()
    )
    pairs = []
    for candidate in all_candidates:
        sim = simulations_map.get(candidate.candidate_id)
        metrics = sim.metrics if (sim and isinstance(sim.metrics, dict)) else {}
        pairs.append((candidate, metrics))
    pairs.sort(key=lambda pair: float(pair[1].get("sharpe") or 0.0), reverse=True)
    return len(all_candidates), pairs[:limit]


def _metric(metrics: dict[str, Any], key: str) -> float:
    return float(metrics.get(key) or 0.0)


def _alpha_rows(top_pairs: list[Any]) -> list[dict[str, Any]]:
    """Equal-weighted rows for the portfolio table."""
    count = len(top_pairs)
    return [
        {
            "alpha_id": candidate.candidate_id,
            "name": f"Alpha {candidate.candidate_id[:8]}",
            "expression": candidate.expression,
            "sharpe": round(_metric(metrics, "sharpe"), 2),
            "fitness": round(_metric(metrics, "fitness"), 2),
            "turnover": round(_metric(metrics, "turnover"), 2),
            "weight": round(1.0 / count, 2),
        }
        for candidate, metrics in top_pairs
    ]


def _mean(values: list[float]) -> float:
    return sum(values) / len(values) if values else 0.0


def _portfolio_aggregates(top_pairs: list[Any]) -> dict[str, Any]:
    """Equal-weight averages over the selected alphas; zeros when none exist."""
    metrics_list = [metrics for _, metrics in top_pairs]
    margins = [
        float(m["margin"])
        for m in metrics_list
        if isinstance(m.get("margin"), (int, float))
    ]
    return {
        "portfolio_sharpe": round(
            _mean([_metric(m, "sharpe") for m in metrics_list]), 2
        ),
        "portfolio_fitness": round(
            _mean([_metric(m, "fitness") for m in metrics_list]), 2
        ),
        "portfolio_turnover": round(
            _mean([_metric(m, "turnover") for m in metrics_list]), 2
        ),
        "max_drawdown": round(
            max((_metric(m, "drawdown") for m in metrics_list), default=0.0), 3
        ),
        "annualized_return": round(
            _mean([_metric(m, "returns") for m in metrics_list]), 3
        ),
        "average_margin_bps": round(_mean(margins) * 10000.0, 1) if margins else None,
    }


def _correlation_placeholder(labels: list[str]) -> dict[str, Any]:
    """Pairwise PnL correlation is not stored per candidate, so off-diagonals are unknown."""
    matrix: list[list[float | None]] = [
        [1.0 if i == j else None for j in range(len(labels))]
        for i in range(len(labels))
    ]
    return {"labels": labels, "matrix": matrix, "available": False}


@router.get("/api/portfolio/summary")
def get_portfolio_summary(settings: Settings = Depends(get_settings)) -> dict[str, Any]:
    engine = create_runtime_engine(settings)
    try:
        with Session(engine) as session:
            total, top_pairs = _top_alpha_pairs(session)
        alphas = _alpha_rows(top_pairs)
        return {
            "total_alphas": total,
            **_portfolio_aggregates(top_pairs),
            "alphas": alphas,
            "correlation_matrix": _correlation_placeholder(
                [str(a["alpha_id"]) for a in alphas]
            ),
        }
    finally:
        engine.dispose()
