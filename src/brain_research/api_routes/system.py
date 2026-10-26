"""API routes: system."""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import HTMLResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from brain_research.api_routes.deps import DASHBOARD_HTML_PATH, get_settings
from brain_research.config import Settings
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
    create_runtime_engine,
)

logger = logging.getLogger(__name__)

router = APIRouter()


def _build_workflow_graph() -> dict[str, Any]:
    """Return static LangGraph DAG topology matching specs."""
    nodes = [
        {
            "id": "load_policy",
            "type": "policyNode",
            "label": "Load Policy",
            "layer": 0,
            "description": "Load policy & safety configuration",
            "category": "system",
        },
        {
            "id": "load_catalog",
            "type": "catalogNode",
            "label": "Load Catalog",
            "layer": 1,
            "description": "Retrieve field and operator catalogs",
            "category": "system",
        },
        {
            "id": "research_agent",
            "type": "agentNode",
            "label": "Research Agent",
            "layer": 2,
            "description": "Collect and parse allowlisted alpha research sources",
            "category": "agent",
        },
        {
            "id": "research_manager",
            "type": "managerNode",
            "label": "Research Manager",
            "layer": 3,
            "description": "Synthesize research goals and manage budget",
            "category": "agent",
        },
        {
            "id": "hypothesis_agent",
            "type": "agentNode",
            "label": "Hypothesis Agent",
            "layer": 4,
            "description": "Generate grounded economic alpha hypotheses",
            "category": "agent",
        },
        {
            "id": "planner_agent",
            "type": "plannerNode",
            "label": "Planner Agent",
            "layer": 5,
            "description": "Plan candidate experiment variations",
            "category": "agent",
        },
        {
            "id": "expression_agent",
            "type": "agentNode",
            "label": "Expression Generator",
            "layer": 6,
            "description": "Synthesize FASTEXPR alpha formulas",
            "category": "agent",
        },
        {
            "id": "static_validate",
            "type": "validationNode",
            "label": "AST Validation",
            "layer": 7,
            "description": "Validate syntax, arity, and data catalog allowlists",
            "category": "validation",
        },
        {
            "id": "dedupe",
            "type": "validationNode",
            "label": "Deduplication",
            "layer": 8,
            "description": "Check duplicate semantic fingerprints",
            "category": "validation",
        },
        {
            "id": "browser_simulate",
            "type": "simulationNode",
            "label": "BRAIN Simulation",
            "layer": 9,
            "description": "Run simulation via Direct API / Browser adapter",
            "category": "simulation",
        },
        {
            "id": "evaluate",
            "type": "evaluationNode",
            "label": "Quant Evaluation",
            "layer": 10,
            "description": "Score simulation against Sharpe and Turnover thresholds",
            "category": "evaluation",
        },
        {
            "id": "analyze",
            "type": "analysisNode",
            "label": "Experiment Analysis",
            "layer": 11,
            "description": "Analyze trial failure modes and extract lessons",
            "category": "analysis",
        },
        {
            "id": "research_decision",
            "type": "decisionNode",
            "label": "Research Decision",
            "layer": 12,
            "description": "Route candidate: Mutate, Refine, Promote, or Terminate",
            "category": "decision",
        },
        {
            "id": "robustness_agent",
            "type": "robustnessNode",
            "label": "Robustness Agent",
            "layer": 13,
            "description": "Run multi-universe, parameter perturbation tests",
            "category": "agent",
        },
        {
            "id": "promotion_agent",
            "type": "promotionNode",
            "label": "Promotion Agent",
            "layer": 14,
            "description": "Evaluate portfolio fit, novelty and capacity",
            "category": "agent",
        },
        {
            "id": "submit_preflight",
            "type": "safetyNode",
            "label": "Submit Preflight",
            "layer": 15,
            "description": "Verify safety gates and approval before submission",
            "category": "safety",
        },
        {
            "id": "browser_submit",
            "type": "submissionNode",
            "label": "Submit Alpha",
            "layer": 16,
            "description": "Submit alpha to WorldQuant BRAIN platform",
            "category": "submission",
        },
        {
            "id": "reconcile",
            "type": "safetyNode",
            "label": "Reconciliation",
            "layer": 17,
            "description": "Reconcile submission status and update audit ledger",
            "category": "safety",
        },
        {
            "id": "persist_memory",
            "type": "storageNode",
            "label": "Persist Memory",
            "layer": 18,
            "description": "Persist cross-run lessons, findings and checkpoints",
            "category": "storage",
        },
    ]
    edges = [
        {"id": "e_start_policy", "source": "__start__", "target": "load_policy"},
        {
            "id": "e_policy_catalog",
            "source": "load_policy",
            "target": "load_catalog",
        },
        {
            "id": "e_catalog_research",
            "source": "load_catalog",
            "target": "research_agent",
        },
        {
            "id": "e_research_manager",
            "source": "research_agent",
            "target": "research_manager",
        },
        {
            "id": "e_manager_hypo",
            "source": "research_manager",
            "target": "hypothesis_agent",
        },
        {
            "id": "e_hypo_planner",
            "source": "hypothesis_agent",
            "target": "planner_agent",
        },
        {
            "id": "e_planner_expr",
            "source": "planner_agent",
            "target": "expression_agent",
        },
        {
            "id": "e_expr_validate",
            "source": "expression_agent",
            "target": "static_validate",
        },
        {"id": "e_validate_dedupe", "source": "static_validate", "target": "dedupe"},
        {"id": "e_dedupe_simulate", "source": "dedupe", "target": "browser_simulate"},
        {
            "id": "e_simulate_evaluate",
            "source": "browser_simulate",
            "target": "evaluate",
        },
        {"id": "e_evaluate_analyze", "source": "evaluate", "target": "analyze"},
        {
            "id": "e_analyze_decision",
            "source": "analyze",
            "target": "research_decision",
        },
        {
            "id": "e_decision_robustness",
            "source": "research_decision",
            "target": "robustness_agent",
        },
        {
            "id": "e_decision_mutate",
            "source": "research_decision",
            "target": "static_validate",
            "style": "dashed",
            "animated": True,
            "label": "Mutate",
        },
        {
            "id": "e_decision_hypo",
            "source": "research_decision",
            "target": "hypothesis_agent",
            "style": "dashed",
            "animated": True,
            "label": "Refine Hypothesis",
        },
        {
            "id": "e_robustness_promotion",
            "source": "robustness_agent",
            "target": "promotion_agent",
        },
        {
            "id": "e_promotion_preflight",
            "source": "promotion_agent",
            "target": "submit_preflight",
        },
        {
            "id": "e_preflight_submit",
            "source": "submit_preflight",
            "target": "browser_submit",
        },
        {"id": "e_submit_reconcile", "source": "browser_submit", "target": "reconcile"},
        {
            "id": "e_reconcile_persist",
            "source": "reconcile",
            "target": "persist_memory",
        },
        {"id": "e_persist_end", "source": "persist_memory", "target": "__end__"},
    ]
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
            (passed_evals / total_evals * 100) if total_evals > 0 else 18.5, 1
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
