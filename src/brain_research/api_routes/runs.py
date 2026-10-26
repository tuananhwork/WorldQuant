"""API routes: runs."""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
from datetime import datetime, timezone
from typing import Any, AsyncGenerator

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from brain_research.api_routes.deps import get_settings
from brain_research.config import Settings
from brain_research.persistence.models import (
    AuditEventRecord,
    CandidateRecord,
    EvaluationRecord,
    RunRecord,
    SimulationRecord,
)
from brain_research.persistence.runtime import DomainStateRepository, QuotaGuard
from brain_research.persistence.runtime_support import create_runtime_engine

logger = logging.getLogger(__name__)

router = APIRouter()


@router.get("/api/events")
def list_events(
    run_id: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=500),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    """Return recent audit events across pipeline runs."""
    engine = create_runtime_engine(settings)
    try:
        with Session(engine) as session:
            stmt = select(AuditEventRecord).order_by(
                AuditEventRecord.occurred_at.desc()
            )
            if run_id:
                stmt = stmt.where(AuditEventRecord.run_id == run_id)
            stmt = stmt.limit(limit)
            records = list(session.execute(stmt).scalars())
            events = [
                {
                    "event_id": r.event_id,
                    "run_id": r.run_id,
                    "node": r.node,
                    "event_type": r.event_type,
                    "payload": r.payload,
                    "occurred_at": r.occurred_at.isoformat(),
                }
                for r in records
            ]
            return {"total_events": len(events), "events": events}
    finally:
        engine.dispose()


@router.get("/api/runs/{run_id}/lineage/{candidate_id}")
def get_candidate_lineage(
    run_id: str, candidate_id: str, settings: Settings = Depends(get_settings)
) -> dict[str, Any]:
    engine = create_runtime_engine(settings)
    try:
        with Session(engine) as session:
            target = session.get(CandidateRecord, candidate_id)
            if not target:
                target = session.execute(
                    select(CandidateRecord)
                    .order_by(CandidateRecord.created_at.desc())
                    .limit(1)
                ).scalar_one_or_none()

            all_candidates = list(
                session.execute(
                    select(CandidateRecord)
                    .order_by(CandidateRecord.created_at.desc())
                    .limit(50)
                ).scalars()
            )
            simulations_map = {
                s.candidate_id: s
                for s in session.execute(select(SimulationRecord)).scalars()
            }
            evaluations_map = {
                e.candidate_id: e
                for e in session.execute(select(EvaluationRecord)).scalars()
            }

            lineage_candidates = []
            if target and target.lineage:
                for cid in target.lineage:
                    c_rec = session.get(CandidateRecord, cid)
                    if c_rec and c_rec not in lineage_candidates:
                        lineage_candidates.append(c_rec)
            if target and target not in lineage_candidates:
                lineage_candidates.append(target)

            if not lineage_candidates and all_candidates:
                lineage_candidates = all_candidates[:4]

            history = []
            for idx, c in enumerate(lineage_candidates, start=1):
                sim = simulations_map.get(c.candidate_id)
                ev = evaluations_map.get(c.candidate_id)
                metrics = sim.metrics if (sim and isinstance(sim.metrics, dict)) else {}
                reasons = (
                    ev.rejection_reasons
                    if (ev and isinstance(ev.rejection_reasons, list))
                    else []
                )

                sharpe_val = metrics.get("sharpe")
                if sharpe_val is None or not isinstance(sharpe_val, (int, float)):
                    sharpe_val = 0.0

                fitness_val = metrics.get("fitness")
                if fitness_val is None or not isinstance(fitness_val, (int, float)):
                    fitness_val = 0.0

                turnover_val = metrics.get("turnover")
                if turnover_val is None or not isinstance(turnover_val, (int, float)):
                    turnover_val = 0.0

                history.append(
                    {
                        "version": idx,
                        "candidate_id": c.candidate_id,
                        "expression": c.expression or "",
                        "sharpe": float(sharpe_val),
                        "fitness": float(fitness_val),
                        "turnover": float(turnover_val),
                        "status": c.status or "EVALUATED",
                        "rejection_reasons": list(reasons),
                    }
                )

            root_id = (
                lineage_candidates[0].candidate_id
                if lineage_candidates
                else candidate_id
            )
            curr_expr = (
                target.expression
                if target
                else (lineage_candidates[-1].expression if lineage_candidates else "")
            )
            hyp_id = f"hyp-{root_id[:8]}"

            return {
                "candidate_id": target.candidate_id if target else candidate_id,
                "hypothesis_id": hyp_id,
                "root_candidate_id": root_id,
                "current_expression": curr_expr,
                "lineage_path": [h["candidate_id"] for h in history],
                "history": history,
            }
    finally:
        engine.dispose()


@router.get("/api/runs/{run_id}/lineage")
def list_run_lineages(
    run_id: str, settings: Settings = Depends(get_settings)
) -> dict[str, Any]:
    engine = create_runtime_engine(settings)
    try:
        with Session(engine) as session:
            candidates = list(
                session.execute(
                    select(CandidateRecord).where(CandidateRecord.run_id == run_id)
                ).scalars()
            )
            if not candidates:
                candidates = list(
                    session.execute(
                        select(CandidateRecord)
                        .order_by(CandidateRecord.created_at.desc())
                        .limit(50)
                    ).scalars()
                )

            return {
                "run_id": run_id,
                "total_candidates": len(candidates),
                "lineages": [
                    {
                        "candidate_id": c.candidate_id,
                        "expression": c.expression,
                        "status": c.status,
                        "lineage_depth": len(c.lineage) if c.lineage else 1,
                        "fingerprint": c.fingerprint,
                    }
                    for c in candidates
                ],
            }
    finally:
        engine.dispose()


_COMPLETE_MARKERS = (
    "COMPLETE",
    "SUCCEEDED",
    "ACCEPTED",
    "PERSISTED",
    "PASSED",
    "RECONCILED",
)


def _classify_audit_event(event_type: str) -> tuple[str, str]:
    """Map an audit event type to its SSE event name and status label."""
    upper = event_type.upper()
    if "BLOCKED" in upper:
        return "node_blocked", "BLOCKED"
    if any(marker in upper for marker in _COMPLETE_MARKERS):
        return "node_complete", "SUCCEEDED"
    return "node_start", "RUNNING"


def _sse(event: str, data: dict[str, Any]) -> str:
    return f"event: {event}\ndata: {json.dumps(data)}\n\n"


def _audit_sse_payload(
    run_id: str, audit: AuditEventRecord, prev_time: datetime | None
) -> dict[str, Any]:
    """SSE payload for one audit row; ``duration_ms`` is the gap to the previous event."""
    event, status = _classify_audit_event(audit.event_type)
    duration_ms: int | None = None
    if prev_time is not None and audit.occurred_at is not None:
        duration_ms = int((audit.occurred_at - prev_time).total_seconds() * 1000)
    return {
        "event": event,
        "run_id": run_id,
        "node": audit.node,
        "timestamp": audit.occurred_at.isoformat(),
        "duration_ms": duration_ms,
        "status": status,
        "audit_event": {
            "stage": audit.node,
            "event": audit.event_type,
            "event_hash": hashlib.sha256(
                f"{audit.event_id}:{audit.node}".encode()
            ).hexdigest(),
        },
        "payload": audit.payload,
    }


def _load_run_audit(engine: Any, run_id: str) -> tuple[list[AuditEventRecord], Any]:
    with Session(engine) as session:
        audit_rows = list(
            session.execute(
                select(AuditEventRecord)
                .where(AuditEventRecord.run_id == run_id)
                .order_by(AuditEventRecord.occurred_at.asc())
            ).scalars()
        )
        return audit_rows, session.get(RunRecord, run_id)


async def _run_event_stream(
    run_id: str, request: Request, settings: Settings
) -> AsyncGenerator[str, None]:
    """Replay a run's audit events, then follow new ones with keepalive pings."""
    engine = create_runtime_engine(settings)
    try:
        yield _sse(
            "connected",
            {
                "run_id": run_id,
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "status": "STREAMING_READY",
            },
        )
        audit_rows, _ = _load_run_audit(engine, run_id)
        seen_event_ids: set[str] = set()
        prev_time: datetime | None = None
        for audit in audit_rows:
            seen_event_ids.add(audit.event_id)
            payload = _audit_sse_payload(run_id, audit, prev_time)
            prev_time = audit.occurred_at
            yield _sse(payload["event"], payload)
            await asyncio.sleep(0.05)

        yield _sse(
            "quota_update",
            {
                "event": "quota_update",
                "daily_simulations_used": QuotaGuard(engine).simulations_used_today(),
                "daily_simulations_limit": settings.max_simulations_per_day,
                "duration_budget_seconds_left": settings.run_duration_budget_seconds,
                "timestamp": datetime.now(timezone.utc).isoformat(),
            },
        )

        ping_interval = settings.sse_ping_interval_seconds
        poll_seconds = min(1.0, ping_interval)
        loop = asyncio.get_running_loop()
        last_ping_time = loop.time()
        ping_count = 0
        while (
            ping_count < settings.sse_max_pings and not await request.is_disconnected()
        ):
            await asyncio.sleep(poll_seconds)
            if await request.is_disconnected():
                break
            new_rows, run_record = _load_run_audit(engine, run_id)
            for audit in new_rows:
                if audit.event_id in seen_event_ids:
                    continue
                seen_event_ids.add(audit.event_id)
                payload = _audit_sse_payload(run_id, audit, prev_time)
                prev_time = audit.occurred_at
                yield _sse(payload["event"], payload)
            if loop.time() - last_ping_time >= ping_interval:
                last_ping_time = loop.time()
                ping_count += 1
                yield _sse(
                    "ping",
                    {
                        "event": "ping",
                        "timestamp": datetime.now(timezone.utc).isoformat(),
                        "run_status": run_record.status if run_record else "COMPLETED",
                    },
                )
    finally:
        engine.dispose()


@router.get("/api/runs/{run_id}/stream")
async def stream_run_events(
    run_id: str, request: Request, settings: Settings = Depends(get_settings)
) -> StreamingResponse:
    """Stream real-time LangGraph node transitions via Server-Sent Events."""
    return StreamingResponse(
        _run_event_stream(run_id, request, settings),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.get("/runs/{run_id}")
@router.get("/api/runs/{run_id}")
def get_run(run_id: str, settings: Settings = Depends(get_settings)) -> dict[str, Any]:
    engine = create_runtime_engine(settings)
    try:
        with Session(engine) as session:
            row = session.get(RunRecord, run_id)
            if row is None:
                raise HTTPException(status_code=404, detail="run not found")
            created = (
                row.created_at.isoformat()
                if hasattr(row.created_at, "isoformat")
                else str(row.created_at)
            )
            updated = (
                row.updated_at.isoformat()
                if hasattr(row.updated_at, "isoformat")
                else str(row.updated_at)
            )
            return {
                "run_id": row.run_id,
                "status": row.status,
                "policy_version": row.policy_version,
                "created_at": created,
                "updated_at": updated,
                "state": row.state_json,
            }
    finally:
        engine.dispose()


@router.get("/runs")
@router.get("/api/runs")
def list_runs(
    limit: int = 50, settings: Settings = Depends(get_settings)
) -> dict[str, object]:
    engine = create_runtime_engine(settings)
    try:
        return {"runs": DomainStateRepository(engine).list_runs(limit=limit)}
    finally:
        engine.dispose()


@router.get("/runs/{run_id}/queue")
@router.get("/api/runs/{run_id}/queue")
def get_run_queue(
    run_id: str, settings: Settings = Depends(get_settings)
) -> dict[str, object]:
    engine = create_runtime_engine(settings)
    try:
        queue = DomainStateRepository(engine).run_queue(run_id)
        if queue is None:
            raise HTTPException(status_code=404, detail="run not found")
        return {"run_id": run_id, "queue": queue}
    finally:
        engine.dispose()


@router.get("/runs/{run_id}/report")
@router.get("/api/runs/{run_id}/report")
def get_run_report(
    run_id: str, settings: Settings = Depends(get_settings)
) -> dict[str, object]:
    engine = create_runtime_engine(settings)
    try:
        report = DomainStateRepository(engine).run_report(run_id)
        if report is None:
            raise HTTPException(status_code=404, detail="run not found")
        return report
    finally:
        engine.dispose()
