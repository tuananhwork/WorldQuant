"""Local FastAPI control plane; it never exposes secrets or browser state."""

from __future__ import annotations

import logging
import uuid
from typing import Any

from fastapi import BackgroundTasks, FastAPI
from fastapi.staticfiles import StaticFiles

from brain_research.api_routes.catalog import router as catalog_router
from brain_research.api_routes.control import router as control_router
from brain_research.api_routes.deps import UI_DIST_DIR
from brain_research.api_routes.memory import router as memory_router
from brain_research.api_routes.runs import router as runs_router
from brain_research.api_routes.schemas import RunStartRequest
from brain_research.api_routes.system import router as system_router
from brain_research.application.service import AutonomousRunService
from brain_research.config import Settings, load_settings
from brain_research.persistence.runtime import DomainStateRepository
from brain_research.persistence.runtime_support import (
    create_runtime_engine,
    initialize_database,
)


def create_app(settings: Settings | None = None) -> FastAPI:
    runtime_settings = settings or load_settings()
    bootstrap_engine = create_runtime_engine(runtime_settings)
    initialize_database(bootstrap_engine)
    DomainStateRepository(bootstrap_engine).reconcile_stale_simulations(
        stale_threshold_seconds=runtime_settings.wqb_simulation_poll_timeout_seconds
    )
    bootstrap_engine.dispose()
    app = FastAPI(title=runtime_settings.app_name, version="0.2.0")
    app.state.settings = runtime_settings
    for router in (
        system_router,
        runs_router,
        memory_router,
        catalog_router,
        control_router,
    ):
        app.include_router(router)
    if UI_DIST_DIR.exists() and (UI_DIST_DIR / "assets").exists():
        app.mount(
            "/assets", StaticFiles(directory=UI_DIST_DIR / "assets"), name="assets"
        )

    @app.post("/runs")
    @app.post("/api/runs")
    @app.post("/runs/start")
    @app.post("/api/runs/start")
    async def start_run(
        request: RunStartRequest, background_tasks: BackgroundTasks
    ) -> dict[str, Any]:
        run_id = request.run_id or f"run-{uuid.uuid4()}"

        def _execute_run_background() -> None:
            service = AutonomousRunService(runtime_settings)
            try:
                if request.loop:
                    service.run_loop(
                        source_uris=request.source_uris or None,
                        run_id=run_id,
                        max_iterations=request.max_iterations,
                    )
                else:
                    service.run_once(
                        source_uris=request.source_uris or None,
                        run_id=run_id,
                    )
            except Exception as e:
                logger.error(f"Background run execution failed for {run_id}: {e}")
            finally:
                service.close()

        background_tasks.add_task(_execute_run_background)

        return {
            "run_id": run_id,
            "status": "ACCEPTED",
            "message": "Run pipeline launched asynchronously in background",
        }

    return app


logger = logging.getLogger(__name__)

_app: FastAPI | None = None


def __getattr__(name: str) -> Any:
    global _app
    if name == "app":
        if _app is None:
            _app = create_app()
        return _app
    raise AttributeError(f"module '{__name__}' has no attribute '{name}'")
