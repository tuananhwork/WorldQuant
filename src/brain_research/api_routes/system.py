"""API routes: system."""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import HTMLResponse
from langgraph.graph import END, START
from sqlalchemy import select
from sqlalchemy.orm import Session

from brain_research.api_routes.deps import DASHBOARD_HTML_PATH, get_settings
from brain_research.config import Settings
from brain_research.graph.autonomous import autonomous_topology
from brain_research.persistence.models import (
    CandidateRecord,
    EvaluationRecord,
    QuotaCounterRecord,
    RunRecord,
    SimulationRecord,
)
from brain_research.persistence.runtime import (
    EmergencyStop,
    PauseControl,
    PolicyApproval,
)
from brain_research.persistence.runtime_support import create_runtime_engine

logger = logging.getLogger(__name__)

router = APIRouter()


# (node type, label, description, category) per graph node, keyed by node id.
_NODE_PRESENTATION: dict[str, tuple[str, str, str, str]] = {
    "load_policy": (
        "policyNode",
        "Load Policy",
        "Load policy & safety configuration",
        "system",
    ),
    "load_catalog": (
        "catalogNode",
        "Load Catalog",
        "Retrieve field and operator catalogs",
        "system",
    ),
    "research_agent": (
        "agentNode",
        "Research Agent",
        "Collect and parse allowlisted alpha research sources",
        "agent",
    ),
    "research_manager": (
        "managerNode",
        "Research Manager",
        "Allocate research budget and actions",
        "agent",
    ),
    "hypothesis_agent": (
        "agentNode",
        "Hypothesis Agent",
        "Generate grounded economic alpha hypotheses",
        "agent",
    ),
    "data_cartographer_agent": (
        "agentNode",
        "Data Cartographer",
        "Map hypothesis concepts to catalog datafields",
        "agent",
    ),
    "planner_agent": (
        "plannerNode",
        "Planner Agent",
        "Plan the next experiment",
        "agent",
    ),
    "expression_agent": (
        "agentNode",
        "Expression Generator",
        "Synthesize FASTEXPR alpha formulas",
        "agent",
    ),
    "static_validate": (
        "validationNode",
        "AST Validation",
        "Validate syntax, arity, and data catalog allowlists",
        "validation",
    ),
    "dedupe": (
        "validationNode",
        "Deduplication",
        "Check duplicate semantic fingerprints",
        "validation",
    ),
    "screening_simulate": (
        "simulationNode",
        "Screening Simulation",
        "Fast screening simulation on a reduced window",
        "simulation",
    ),
    "screening_evaluate": (
        "evaluationNode",
        "Screening Evaluation",
        "Relaxed-threshold screening gate",
        "evaluation",
    ),
    "browser_simulate": (
        "simulationNode",
        "BRAIN Simulation",
        "Run simulation via Direct API / Browser adapter",
        "simulation",
    ),
    "evaluate": (
        "evaluationNode",
        "Quant Evaluation",
        "Score simulation against policy thresholds",
        "evaluation",
    ),
    "analyze": (
        "analysisNode",
        "Experiment Analysis",
        "Analyze trial failure modes and extract lessons",
        "analysis",
    ),
    "research_decision": (
        "decisionNode",
        "Research Decision",
        "Route the candidate: continue, pivot, optimize or promote",
        "decision",
    ),
    "optimize_agent": (
        "agentNode",
        "Optimizer",
        "Post-evaluation settings and variant optimization",
        "agent",
    ),
    "robustness_agent": (
        "robustnessNode",
        "Robustness Agent",
        "Run multi-universe, parameter perturbation tests",
        "agent",
    ),
    "promotion_agent": (
        "promotionNode",
        "Promotion Agent",
        "Evaluate portfolio fit, novelty and capacity",
        "agent",
    ),
    "submit_preflight": (
        "safetyNode",
        "Submit Preflight",
        "Verify safety gates and approval before submission",
        "safety",
    ),
    "browser_submit": (
        "submissionNode",
        "Submit Alpha",
        "Submit alpha to WorldQuant BRAIN platform",
        "submission",
    ),
    "reconcile": (
        "safetyNode",
        "Reconciliation",
        "Reconcile submission status and update audit ledger",
        "safety",
    ),
    "persist_memory": (
        "storageNode",
        "Persist Memory",
        "Persist cross-run lessons, findings and checkpoints",
        "storage",
    ),
}


def _build_workflow_graph() -> dict[str, Any]:
    """Topology of the autonomous LangGraph, derived from the compiled wiring."""
    node_names, topology = autonomous_topology()
    layer = {name: index for index, name in enumerate(node_names)}
    nodes = [
        {
            "id": name,
            "type": _NODE_PRESENTATION[name][0],
            "label": _NODE_PRESENTATION[name][1],
            "layer": layer[name],
            "description": _NODE_PRESENTATION[name][2],
            "category": _NODE_PRESENTATION[name][3],
        }
        for name in node_names
    ]
    edges: list[dict[str, Any]] = []
    for source, target, conditional in topology:
        edge: dict[str, Any] = {
            "id": f"e_{source}_{target}",
            "source": "__start__" if source == START else source,
            "target": "__end__" if target == END else target,
        }
        is_feedback = layer.get(target, len(layer)) <= layer.get(source, -1)
        if conditional and is_feedback:
            edge.update({"style": "dashed", "animated": True, "label": "Feedback"})
        edges.append(edge)
    return {"nodes": nodes, "edges": edges}


@router.get("/healthz")
@router.get("/api/healthz")
def healthz() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/readyz")
def readyz(settings: Settings = Depends(get_settings)) -> dict[str, Any]:
    engine = create_runtime_engine(settings)
    try:
        with engine.connect() as connection:
            connection.exec_driver_sql("SELECT 1")
        stop = EmergencyStop(settings.emergency_stop_path)
        pause = PauseControl(settings.pause_path)
        return {
            "status": "ready",
            "emergency_stop": stop.is_set(),
            "paused": pause.is_set(),
        }
    except Exception as exc:
        raise HTTPException(status_code=503, detail="database is not ready") from exc
    finally:
        engine.dispose()


@router.get("/", response_class=HTMLResponse)
@router.get("/ui", response_class=HTMLResponse)
def serve_dashboard() -> HTMLResponse:
    """Serve the single-page Quant Terminal Web UI Dashboard."""
    if DASHBOARD_HTML_PATH.exists():
        return HTMLResponse(content=DASHBOARD_HTML_PATH.read_text(encoding="utf-8"))
    return HTMLResponse(
        content="<h1>WorldQuant BRAIN Dashboard UI is loading...</h1>",
        status_code=200,
    )


@router.get("/api/stats")
@router.get("/api/telemetry")
def get_system_stats(settings: Settings = Depends(get_settings)) -> dict[str, Any]:
    """Aggregate telemetry, simulation quotas, and operational statuses."""
    engine = create_runtime_engine(settings)
    stop = EmergencyStop(settings.emergency_stop_path)
    pause = PauseControl(settings.pause_path)
    approval = PolicyApproval(settings.policy_approval_path)

    try:
        with Session(engine) as session:
            runs = list(session.execute(select(RunRecord)).scalars())
            candidates = list(session.execute(select(CandidateRecord)).scalars())
            evaluations = list(session.execute(select(EvaluationRecord)).scalars())
            simulations = list(session.execute(select(SimulationRecord)).scalars())

            today_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")
            quota_row = session.execute(
                select(QuotaCounterRecord)
                .where(QuotaCounterRecord.counter_key == "daily_simulations")
                .where(QuotaCounterRecord.quota_day == today_str)
            ).scalar_one_or_none()
            daily_sim_used = quota_row.used if quota_row else len(simulations)

        total_runs = len(runs)
        active_runs = sum(
            1 for r in runs if r.status in ("RUNNING", "PENDING", "IN_PROGRESS")
        )
        passed_evals = sum(1 for e in evaluations if e.passed)
        total_evals = len(evaluations)
        pass_yield = round(
            (passed_evals / total_evals * 100) if total_evals > 0 else 0.0, 1
        )

        status_str = "IDLE"
        if stop.is_set():
            status_str = "EMERGENCY_STOPPED"
        elif pause.is_set():
            status_str = "PAUSED"
        elif active_runs > 0:
            status_str = "RUNNING"

        return {
            "status": status_str,
            "emergency_stop": stop.is_set(),
            "paused": pause.is_set(),
            "policy_approval": approval.is_approved(),
            "autonomous_submit_enabled": (settings.autonomous_submit_enabled),
            "daily_simulations_used": min(
                daily_sim_used, settings.max_simulations_per_day
            ),
            "daily_simulations_limit": settings.max_simulations_per_day,
            "duration_budget_seconds_left": (settings.run_duration_budget_seconds),
            "pass_yield_pct": pass_yield,
            "total_runs": total_runs,
            "active_runs": active_runs,
            "total_candidates": len(candidates),
            "total_simulations": len(simulations),
            "total_evaluations": total_evals,
            "database_connected": True,
        }
    except Exception:
        return {
            "status": (
                "EMERGENCY_STOPPED"
                if stop.is_set()
                else ("PAUSED" if pause.is_set() else "IDLE")
            ),
            "emergency_stop": stop.is_set(),
            "paused": pause.is_set(),
            "policy_approval": approval.is_approved(),
            "autonomous_submit_enabled": (settings.autonomous_submit_enabled),
            "daily_simulations_used": 0,
            "daily_simulations_limit": settings.max_simulations_per_day,
            "duration_budget_seconds_left": (settings.run_duration_budget_seconds),
            "pass_yield_pct": 0.0,
            "total_runs": 0,
            "active_runs": 0,
            "total_candidates": 0,
            "total_simulations": 0,
            "total_evaluations": 0,
            "database_connected": False,
        }
    finally:
        engine.dispose()


@router.get("/api/workflow/graph")
def get_workflow_graph() -> dict[str, Any]:
    """Return static DAG nodes and edges for React Flow Canvas visualization."""
    return _build_workflow_graph()
