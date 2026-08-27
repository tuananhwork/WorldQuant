"""Local FastAPI control plane; it never exposes secrets or browser state."""

from __future__ import annotations

from typing import Any

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from brain_research.application.service import AutonomousRunService
from brain_research.config import Settings, load_settings
from brain_research.persistence.models import RunRecord
from brain_research.persistence.runtime import (
    DomainStateRepository,
    EmergencyStop,
    PauseControl,
    PolicyApproval,
    create_runtime_engine,
    initialize_database,
)


class RunStartRequest(BaseModel):
    """Bounded local run request; source URLs remain allowlist-checked in service."""

    run_id: str | None = Field(default=None, max_length=128)
    source_uris: list[str] = Field(default_factory=list, max_length=8)
    loop: bool = False
    max_iterations: int | None = Field(default=None, ge=1, le=10_000)


class PolicyApprovalRequest(BaseModel):
    """Require an explicit acknowledgement before enabling submit in service."""

    confirm: bool = False


def create_app(settings: Settings | None = None) -> FastAPI:
    runtime_settings = settings or load_settings()
    bootstrap_engine = create_runtime_engine(runtime_settings)
    initialize_database(bootstrap_engine)
    bootstrap_engine.dispose()
    app = FastAPI(title=runtime_settings.app_name, version="0.1.0")

    @app.get("/healthz")
    def healthz() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/readyz")
    def readyz() -> dict[str, Any]:
        engine = create_runtime_engine(runtime_settings)
        try:
            with engine.connect() as connection:
                connection.exec_driver_sql("SELECT 1")
            stop = EmergencyStop(runtime_settings.emergency_stop_path)
            pause = PauseControl(runtime_settings.pause_path)
            return {
                "status": "ready",
                "emergency_stop": stop.is_set(),
                "paused": pause.is_set(),
            }
        except Exception as exc:
            raise HTTPException(
                status_code=503, detail="database is not ready"
            ) from exc
        finally:
            engine.dispose()

    @app.get("/runs/{run_id}")
    def get_run(run_id: str) -> dict[str, Any]:
        engine = create_runtime_engine(runtime_settings)
        try:
            with Session(engine) as session:
                row = session.get(RunRecord, run_id)
                if row is None:
                    raise HTTPException(status_code=404, detail="run not found")
                return {
                    "run_id": row.run_id,
                    "status": row.status,
                    "policy_version": row.policy_version,
                    "created_at": row.created_at.isoformat(),
                    "updated_at": row.updated_at.isoformat(),
                    "state": row.state_json,
                }
        finally:
            engine.dispose()

    @app.get("/runs")
    def list_runs() -> dict[str, object]:
        engine = create_runtime_engine(runtime_settings)
        try:
            return {"runs": DomainStateRepository(engine).list_runs()}
        finally:
            engine.dispose()

    @app.get("/runs/{run_id}/queue")
    def get_run_queue(run_id: str) -> dict[str, object]:
        engine = create_runtime_engine(runtime_settings)
        try:
            queue = DomainStateRepository(engine).run_queue(run_id)
            if queue is None:
                raise HTTPException(status_code=404, detail="run not found")
            return {"run_id": run_id, "queue": queue}
        finally:
            engine.dispose()

    @app.get("/runs/{run_id}/report")
    def get_run_report(run_id: str) -> dict[str, object]:
        engine = create_runtime_engine(runtime_settings)
        try:
            report = DomainStateRepository(engine).run_report(run_id)
            if report is None:
                raise HTTPException(status_code=404, detail="run not found")
            return report
        finally:
            engine.dispose()

    @app.post("/control/emergency-stop")
    def set_emergency_stop() -> dict[str, bool]:
        stop = EmergencyStop(runtime_settings.emergency_stop_path)
        stop.set()
        return {"active": True}

    @app.delete("/control/emergency-stop")
    def clear_emergency_stop() -> dict[str, bool]:
        stop = EmergencyStop(runtime_settings.emergency_stop_path)
        stop.clear()
        return {"active": False}

    @app.post("/control/pause")
    def set_pause() -> dict[str, bool]:
        pause = PauseControl(runtime_settings.pause_path)
        pause.set()
        return {"paused": True}

    @app.delete("/control/pause")
    def clear_pause() -> dict[str, bool]:
        pause = PauseControl(runtime_settings.pause_path)
        pause.clear()
        return {"paused": False}

    @app.post("/control/policy-approval")
    def approve_policy(request: PolicyApprovalRequest) -> dict[str, bool]:
        if not request.confirm:
            raise HTTPException(status_code=400, detail="confirm must be true")
        approval = PolicyApproval(runtime_settings.policy_approval_path)
        approval.approve()
        return {"approved": True}

    @app.post("/runs")
    def start_run(request: RunStartRequest) -> dict[str, Any]:
        service = AutonomousRunService(runtime_settings)
        try:
            if request.loop:
                try:
                    results = service.run_loop(
                        source_uris=request.source_uris or None,
                        run_id=request.run_id,
                        max_iterations=request.max_iterations,
                    )
                except RuntimeError as exc:
                    raise HTTPException(status_code=409, detail=str(exc)) from exc
                return {
                    "run_id": results[-1].run_id if results else request.run_id,
                    "iterations": [
                        {
                            "iteration_id": result.iteration_id,
                            "status": result.status.value,
                            "current_node": result.current_node,
                        }
                        for result in results
                    ],
                }
            result = service.run_once(
                source_uris=request.source_uris or None,
                run_id=request.run_id,
            )
            return {
                "run_id": result.run_id,
                "status": result.status.value,
                "current_node": result.current_node,
            }
        finally:
            service.close()

    return app


app = create_app()
