#!/usr/bin/env python3
"""CLI script to run a quick single-alpha simulation directly against WorldQuant BRAIN platform."""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
from pathlib import Path
from typing import Any

# Ensure src is on Python path
repo_root = Path(__file__).resolve().parent.parent
if str(repo_root / "src") not in sys.path:
    sys.path.insert(0, str(repo_root / "src"))

from brain_research.adapters.direct_api import BrainDirectApiAdapter  # noqa: E402
from brain_research.config import load_settings  # noqa: E402
from brain_research.domain.models_execution import SimulationRequest


def run_quick_simulation(
    expression: str,
    *,
    region: str = "USA",
    universe: str = "TOP3000",
    delay: int = 1,
    neutralization: str = "SUBINDUSTRY",
    decay: int = 6,
    truncation: float = 0.08,
    pasteurization: str = "ON",
    unit_handling: str = "VERIFY",
    nan_handling: str = "OFF",
    submit_check: bool = False,
) -> dict[str, Any]:
    """Execute a single alpha simulation via BrainDirectApiAdapter.

    Args:
        expression: FASTEXPR alpha formula string.
        region: Geographic region (e.g. USA, EUR, ASI).
        universe: Instrument universe (e.g. TOP3000, TOP500).
        delay: Simulation delay in days.
        neutralization: Portfolio neutralization grouping.
        decay: Decay linear parameter.
        truncation: Max portfolio weight per asset.
        pasteurization: Pasteurization setting.
        unit_handling: Unit handling mode.
        nan_handling: NaN handling setting.
        submit_check: If True and simulation yields an alpha_id, run platform pre-submission checks.

    Returns:
        Structured simulation result dict containing metrics, checks, submission_checks, and alpha ID.
    """
    settings = load_settings()
    adapter = BrainDirectApiAdapter(settings=settings)

    expression_hash = hashlib.sha256(expression.encode("utf-8")).hexdigest()
    candidate_id = f"quick-sim-{expression_hash[:12]}"

    sim_settings = {
        "instrumentType": "EQUITY",
        "region": region,
        "universe": universe,
        "delay": str(delay),
        "decay": str(decay),
        "neutralization": neutralization,
        "truncation": str(truncation),
        "pasteurization": pasteurization,
        "unitHandling": unit_handling,
        "nanHandling": nan_handling,
    }

    sim_request = SimulationRequest(
        operation_key=f"{candidate_id}:{int(time.time())}",
        candidate_id=candidate_id,
        expression=expression,
        settings=sim_settings,
    )

    sim_result = adapter.simulate(sim_request)

    status_val = (
        sim_result.status.value
        if hasattr(sim_result.status, "value")
        else str(sim_result.status)
    )
    exec_mode_val = (
        sim_result.execution_mode.value
        if hasattr(sim_result.execution_mode, "value")
        else str(sim_result.execution_mode)
    )

    submission_checks_data: dict[str, Any] | None = None
    if submit_check and sim_result.alpha_id:
        try:
            submission_checks_data = adapter.check_submission(sim_result.alpha_id)
        except Exception as exc:
            submission_checks_data = {"error": str(exc)}

    metrics = sim_result.metrics or {}

    return {
        "expression": expression,
        "simulation_id": sim_result.simulation_id,
        "status": status_val,
        "alpha_id": sim_result.alpha_id,
        "execution_mode": exec_mode_val,
        "sharpe": metrics.get("sharpe"),
        "fitness": metrics.get("fitness"),
        "turnover": metrics.get("turnover"),
        "returns": metrics.get("returns"),
        "drawdown": metrics.get("drawdown"),
        "margin": metrics.get("margin"),
        "metrics": metrics,
        "metric_sets": sim_result.metric_sets,
        "checks": sim_result.checks,
        "submission_checks": submission_checks_data,
        "pnl_length": len(sim_result.pnl_series) if sim_result.pnl_series else 0,
        "error_message": sim_result.error_message,
        "observed_at": (
            sim_result.observed_at.isoformat() if sim_result.observed_at else None
        ),
    }


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Simulate a single Alpha expression directly via WQ Brain API."
    )
    parser.add_argument("expression", help="Alpha expression formula to simulate")
    parser.add_argument("--region", default="USA", help="Region (default: USA)")
    parser.add_argument(
        "--universe", default="TOP3000", help="Universe (default: TOP3000)"
    )
    parser.add_argument("--delay", type=int, default=1, help="Delay (default: 1)")
    parser.add_argument("--decay", type=int, default=6, help="Decay (default: 6)")
    parser.add_argument(
        "--neutralization",
        default="SUBINDUSTRY",
        help="Neutralization (default: SUBINDUSTRY)",
    )
    parser.add_argument(
        "--truncation", type=float, default=0.08, help="Truncation (default: 0.08)"
    )
    parser.add_argument(
        "--pasteurization",
        default="ON",
        help="Pasteurization (default: ON)",
    )
    parser.add_argument(
        "--unit-handling",
        default="VERIFY",
        help="Unit handling (default: VERIFY)",
    )
    parser.add_argument(
        "--nan-handling",
        default="OFF",
        help="NaN handling (default: OFF)",
    )
    parser.add_argument(
        "--submit-check",
        action="store_true",
        help="Perform platform submission check after simulation",
    )
    parser.add_argument("--json", action="store_true", help="Output result as JSON")

    args = parser.parse_args()

    try:
        res = run_quick_simulation(
            args.expression,
            region=args.region,
            universe=args.universe,
            delay=args.delay,
            decay=args.decay,
            neutralization=args.neutralization,
            truncation=args.truncation,
            pasteurization=args.pasteurization,
            unit_handling=args.unit_handling,
            nan_handling=args.nan_handling,
            submit_check=args.submit_check,
        )
    except Exception as exc:
        print(f"Error executing simulation: {exc}", file=sys.stderr)
        return 1

    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        print("=" * 60)
        print("WORLDQUANT BRAIN — QUICK SIMULATION RESULT")
        print("=" * 60)
        print(f"Expression : {res['expression']}")
        print(f"Status     : {res['status']}")
        print(f"Alpha ID   : {res['alpha_id'] or 'N/A'}")
        print(f"Exec Mode  : {res['execution_mode']}")
        print("-" * 60)
        print("METRICS:")
        print(f"  Sharpe   : {res['sharpe'] if res['sharpe'] is not None else 'N/A'}")
        print(f"  Fitness  : {res['fitness'] if res['fitness'] is not None else 'N/A'}")
        print(f"  Turnover : {res['turnover'] if res['turnover'] is not None else 'N/A'}")
        print(f"  Returns  : {res['returns'] if res['returns'] is not None else 'N/A'}")
        print(f"  Drawdown : {res['drawdown'] if res['drawdown'] is not None else 'N/A'}")
        print(f"  PnL Days : {res['pnl_length']}")
        print("-" * 60)
        if res.get("checks"):
            print(f"CHECKS     : {len(res['checks'])} platform criteria evaluated")
            for chk in res["checks"]:
                name = chk.get("name", "UNNAMED")
                result_str = chk.get("result") or chk.get("status") or "UNKNOWN"
                print(f"  - {name}: {result_str}")
        if res.get("submission_checks"):
            print("-" * 60)
            print("PLATFORM SUBMISSION CHECKS (--submit-check):")
            sub_chk = res["submission_checks"]
            if "error" in sub_chk:
                print(f"  Error: {sub_chk['error']}")
            else:
                is_checks = (sub_chk.get("is", {}) or {}).get("checks", sub_chk.get("checks", []))
                if isinstance(is_checks, list):
                    for c in is_checks:
                        if isinstance(c, dict):
                            print(f"  - {c.get('name')}: {c.get('result') or c.get('status')}")
                else:
                    print(f"  Raw checks: {sub_chk}")

    return 0 if res["status"] in ("SUCCEEDED", "COMPLETED") else 1


if __name__ == "__main__":
    raise SystemExit(main())
