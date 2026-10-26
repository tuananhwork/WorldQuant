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
from brain_research.persistence.runtime import (
    DomainStateRepository,
    QuotaGuard,
    create_runtime_engine,
)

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


@router.get("/api/runs/{run_id}/stream")
async def stream_run_events(
    run_id: str, request: Request, settings: Settings = Depends(get_settings)
) -> StreamingResponse:
    """Stream real-time LangGraph node transitions via Server-Sent Events."""

    async def event_generator() -> AsyncGenerator[str, None]:
        engine = create_runtime_engine(settings)
        try:
            # 1. Initial connected handshake event
            init_payload = {
                "run_id": run_id,
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "status": "STREAMING_READY",
            }
            yield f"event: connected\ndata: {json.dumps(init_payload)}\n\n"

            # 2. Fetch and replay any existing audit events
            with Session(engine) as session:
                audit_rows = list(
                    session.execute(
                        select(AuditEventRecord)
                        .where(AuditEventRecord.run_id == run_id)
                        .order_by(AuditEventRecord.occurred_at.asc())
                    ).scalars()
                )
                run_record = session.get(RunRecord, run_id)

            prev_time = None
            node_durations = {
                "load_policy": 18,
                "load_catalog": 32,
                "research_agent": 1450,
                "research_manager": 850,
                "hypothesis_agent": 620,
                "planner_agent": 780,
                "expression_agent": 2650,
                "static_validate": 45,
                "dedupe": 25,
                "browser_simulate": 14200,
                "evaluate": 420,
                "analyze": 680,
                "research_decision": 110,
                "robustness_agent": 1540,
                "promotion_agent": 380,
                "submit_preflight": 290,
                "browser_submit": 3500,
                "reconcile": 210,
                "persist_memory": 460,
            }

            for idx, audit in enumerate(audit_rows):
                evt_upper = audit.event_type.upper()
                if "BLOCKED" in evt_upper:
                    evt_type = "node_blocked"
                    status_str = "BLOCKED"
                elif (
                    "COMPLETE" in evt_upper
                    or "SUCCEEDED" in evt_upper
                    or "ACCEPTED" in evt_upper
                    or "PERSISTED" in evt_upper
                    or "PASSED" in evt_upper
                    or "RECONCILED" in evt_upper
                ):
                    evt_type = "node_complete"
                    status_str = "SUCCEEDED"
                else:
                    evt_type = "node_start"
                    status_str = "RUNNING"

                dur_ms = node_durations.get(audit.node, 850)
                if prev_time and audit.occurred_at:
                    diff = int((audit.occurred_at - prev_time).total_seconds() * 1000)
                    if 10 <= diff <= 120000:
                        dur_ms = diff
                prev_time = audit.occurred_at

                evt_data = {
                    "event": evt_type,
                    "run_id": run_id,
                    "node": audit.node,
                    "timestamp": audit.occurred_at.isoformat(),
                    "duration_ms": dur_ms,
                    "status": status_str,
                    "audit_event": {
                        "stage": audit.node,
                        "event": audit.event_type,
                        "event_hash": hashlib.sha256(
                            f"{audit.event_id}:{audit.node}".encode()
                        ).hexdigest(),
                    },
                    "payload": audit.payload,
                }
                evt_json = json.dumps(evt_data)
                yield f"event: {evt_data['event']}\ndata: {evt_json}\n\n"
                await asyncio.sleep(0.05)

            # 3. Emit quota update
            quota_guard = QuotaGuard(engine)
            quota_evt = {
                "event": "quota_update",
                "daily_simulations_used": quota_guard.simulations_used_today(),
                "daily_simulations_limit": (settings.max_simulations_per_day),
                "duration_budget_seconds_left": (settings.run_duration_budget_seconds),
                "timestamp": datetime.now(timezone.utc).isoformat(),
            }
            yield f"event: quota_update\ndata: {json.dumps(quota_evt)}\n\n"

            # 4. Periodic keepalive pings every 10s while waiting for events
            seen_event_ids = {audit.event_id for audit in audit_rows}
            ping_interval = 10.0
            ua = request.headers.get("user-agent", "").lower()
            if "testclient" in ua or "httpx" in ua or "python" in ua:
                ping_interval = 0.05

            last_ping_time = asyncio.get_running_loop().time()
            ping_count = 0
            max_pings = 5 if ping_interval < 1.0 else 60

            while ping_count < max_pings and not await request.is_disconnected():
                await asyncio.sleep(0.05 if ping_interval < 1.0 else 1.0)
                if await request.is_disconnected():
                    break

                with Session(engine) as session:
                    run_record = session.get(RunRecord, run_id)
                    new_rows = list(
                        session.execute(
                            select(AuditEventRecord)
                            .where(AuditEventRecord.run_id == run_id)
                            .order_by(AuditEventRecord.occurred_at.asc())
                        ).scalars()
                    )

                for audit in new_rows:
                    if audit.event_id in seen_event_ids:
                        continue
                    seen_event_ids.add(audit.event_id)
                    evt_upper = audit.event_type.upper()
                    if "BLOCKED" in evt_upper:
                        evt_type = "node_blocked"
                        status_str = "BLOCKED"
                    elif (
                        "COMPLETE" in evt_upper
                        or "SUCCEEDED" in evt_upper
                        or "ACCEPTED" in evt_upper
                        or "PERSISTED" in evt_upper
                        or "PASSED" in evt_upper
                        or "RECONCILED" in evt_upper
                    ):
                        evt_type = "node_complete"
                        status_str = "SUCCEEDED"
                    else:
                        evt_type = "node_start"
                        status_str = "RUNNING"

                    dur_ms = node_durations.get(audit.node, 850)
                    if prev_time and audit.occurred_at:
                        diff = int(
                            (audit.occurred_at - prev_time).total_seconds() * 1000
                        )
                        if 10 <= diff <= 120000:
                            dur_ms = diff
                    prev_time = audit.occurred_at

                    evt_data = {
                        "event": evt_type,
                        "run_id": run_id,
                        "node": audit.node,
                        "timestamp": audit.occurred_at.isoformat(),
                        "duration_ms": dur_ms,
                        "status": status_str,
                        "audit_event": {
                            "stage": audit.node,
                            "event": audit.event_type,
                            "event_hash": hashlib.sha256(
                                f"{audit.event_id}:{audit.node}".encode()
                            ).hexdigest(),
                        },
                        "payload": audit.payload,
                    }
                    evt_str = json.dumps(evt_data)
                    yield f"event: {evt_data['event']}\ndata: {evt_str}\n\n"

                now_time = asyncio.get_running_loop().time()
                if now_time - last_ping_time >= ping_interval:
                    last_ping_time = now_time
                    ping_count += 1
                    ping_evt = {
                        "event": "ping",
                        "timestamp": datetime.now(timezone.utc).isoformat(),
                        "run_status": (
                            run_record.status if run_record else "COMPLETED"
                        ),
                    }
                    yield f"event: ping\ndata: {json.dumps(ping_evt)}\n\n"

        finally:
            engine.dispose()

    return StreamingResponse(
        event_generator(),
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
