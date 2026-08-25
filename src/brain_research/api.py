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
    EmergencyStop,
    create_runtime_engine,
    initialize_database,
)


class RunStartRequest(BaseModel):
    """Bounded local run request; source URLs remain allowlist-checked in service."""

    run_id: str | None = Field(default=None, max_length=128)
    source_uris: list[str] = Field(default_factory=list, max_length=8)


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
            return {"status": "ready", "emergency_stop": stop.is_set()}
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

    @app.post("/runs")
    def start_run(request: RunStartRequest) -> dict[str, Any]:
        service = AutonomousRunService(runtime_settings)
        try:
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
