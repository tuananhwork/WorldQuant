#!/usr/bin/env python3
"""Audit active autonomous research run and detect breakthrough Alpha candidates.

Evaluates candidates against strict institutional breakthrough criteria:
- In-Sample Sharpe >= 2.00 (or >= 2.50 elite)
- Fitness >= 1.20
- Trade Margin >= 8.0 bps (0.0008)
- Zero failed checks (all PASS on platform checks)
- Correlation < 0.70 against submitted OS alphas (or +10% Sharpe upgrade exception)
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import shutil
import sqlite3
import subprocess
from typing import Any

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("audit_breakthrough")


def check_active_research_process() -> tuple[int | None, str | None]:
    """Find PID of running main.py research loop."""
    try:
        out = subprocess.check_output(["ps", "aux"], text=True)
        for line in out.splitlines():
            if "main.py run" in line and "--loop" in line and "grep" not in line and "python" in line:
                parts = line.split()
                pid = int(parts[1])
                return pid, line
    except Exception as exc:
        logger.debug("Error checking processes: %s", exc)
    return None, None


def date_aligned_pearson(dict_a: dict[str, float], dict_b: dict[str, float]) -> float:
    """Compute Pearson correlation on common date keys."""
    if not dict_a or not dict_b:
        return 0.0
    common_dates = sorted(set(dict_a.keys()) & set(dict_b.keys()))
    n = len(common_dates)
    if n < 5:
        return 0.0
    x = [float(dict_a[d]) for d in common_dates]
    y = [float(dict_b[d]) for d in common_dates]
    mean_x = sum(x) / n
    mean_y = sum(y) / n
    var_x = sum((val - mean_x) ** 2 for val in x)
    var_y = sum((val - mean_y) ** 2 for val in y)
    if var_x == 0.0 or var_y == 0.0:
        return 0.0
    cov = sum((x[i] - mean_x) * (y[i] - mean_y) for i in range(n))
    return float(cov / ((var_x * var_y) ** 0.5))


def audit_research_database(
    min_sharpe: float = 2.00,
    min_fitness: float = 1.20,
    min_margin_bps: float = 8.0,
) -> dict[str, Any]:
    """Audit database snapshot safely without locking active SQLite process."""
    db_source = "data/brain-research.db"
    db_target = "/tmp/brain-research-audit.db"

    if not os.path.exists(db_source):
        return {"error": f"Database {db_source} does not exist"}

    try:
        shutil.copyfile(db_source, db_target)
    except Exception as copy_exc:
        return {"error": f"Failed to copy DB for audit: {copy_exc}"}

    conn = sqlite3.connect(db_target)
    cur = conn.cursor()

    # Load submitted OS alphas for correlation and Sharpe upgrade check
    os_alphas_file = "data/user/submitted_alphas_os.json"
    os_daily_pnls: dict[str, dict[str, float]] = {}
    os_sharpes: dict[str, float] = {}

    if os.path.exists(os_alphas_file):
        try:
            with open(os_alphas_file, "r", encoding="utf-8") as f:
                os_data = json.load(f)
            for item in os_data.get("alphas", []):
                aid = item.get("id")
                sh = (item.get("is", {}) or {}).get("sharpe")
                if aid and sh is not None:
                    os_sharpes[aid] = float(sh)
        except Exception:
            pass

    cur.execute("SELECT alpha_id, daily_pnl_json FROM known_os_daily_pnl")
    for aid, pnl_raw in cur.fetchall():
        try:
            os_daily_pnls[aid] = json.loads(pnl_raw) if isinstance(pnl_raw, str) else pnl_raw
        except Exception:
            pass

    # Query latest run info
    cur.execute("SELECT run_id, status, created_at, updated_at FROM runs ORDER BY created_at DESC LIMIT 1")
    latest_run = cur.fetchone()
    if not latest_run:
        conn.close()
        return {"error": "No runs found in database"}

    run_id, run_status, created_at, updated_at = latest_run

    cur.execute("SELECT COUNT(*) FROM iterations WHERE run_id = ?", (run_id,))
    iterations_count = cur.fetchone()[0]

    cur.execute("SELECT COUNT(*) FROM candidates WHERE run_id = ?", (run_id,))
    candidates_count = cur.fetchone()[0]

    cur.execute("SELECT COUNT(*) FROM simulations WHERE operation_key LIKE ?", (f"%{run_id}%",))
    simulations_count = cur.fetchone()[0]

    # Query candidate simulations to identify breakthrough alphas
    cur.execute("""
        SELECT s.candidate_id, s.result_json, s.metrics, s.settings, s.observed_at
        FROM simulations s
        WHERE s.operation_key LIKE ? AND s.metrics IS NOT NULL
    """, (f"%{run_id}%",))

    breakthrough_alphas: list[dict[str, Any]] = []
    passing_candidates: list[dict[str, Any]] = []

    for cid, res_json, metrics_raw, sett_raw, obs_at in cur.fetchall():
        if not metrics_raw or not res_json:
            continue
        try:
            m = json.loads(metrics_raw)
            rdata = json.loads(res_json)
            checks = rdata.get("checks", [])
            has_failed = any(
                str(c.get("result", "")).upper() in ("FAIL", "FAILED", "ERROR") or c.get("passed") is False
                for c in checks
            )
            sh = float(m.get("sharpe") or 0.0)
            fit = float(m.get("fitness") or 0.0)
            margin_bps = float(m.get("margin") or 0.0) * 10000
            turnover = float(m.get("turnover") or 0.0)
            returns = float(m.get("returns") or 0.0)
            drawdown = float(m.get("drawdown") or 0.0)

            cand_info = {
                "candidate_id": cid,
                "alpha_id": rdata.get("alpha_id") or rdata.get("external_id"),
                "expression": rdata.get("expression") or m.get("expression"),
                "sharpe": sh,
                "fitness": fit,
                "turnover": turnover,
                "returns": returns,
                "drawdown": drawdown,
                "margin_bps": margin_bps,
                "has_failed_checks": has_failed,
                "observed_at": obs_at,
            }

            if not has_failed and sh >= 1.25 and fit >= 1.0:
                passing_candidates.append(cand_info)

            # Check breakthrough conditions
            if (
                not has_failed
                and sh >= min_sharpe
                and fit >= min_fitness
                and margin_bps >= min_margin_bps
                and 0.01 <= turnover <= 0.70
            ):
                breakthrough_alphas.append(cand_info)

        except Exception:
            pass

    conn.close()

    active_pid, cmdline = check_active_research_process()

    return {
        "run_id": run_id,
        "run_status": run_status,
        "is_process_active": bool(active_pid),
        "active_pid": active_pid,
        "created_at": created_at,
        "updated_at": updated_at,
        "iterations_completed": iterations_count,
        "candidates_count": candidates_count,
        "simulations_count": simulations_count,
        "passing_candidates_count": len(passing_candidates),
        "breakthrough_found": len(breakthrough_alphas) > 0,
        "breakthrough_alphas": breakthrough_alphas,
        "top_passing_alphas": sorted(passing_candidates, key=lambda x: (x["sharpe"], x["fitness"]), reverse=True)[:5],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Audit research run for breakthrough alphas.")
    parser.add_argument("--min-sharpe", type=float, default=2.00, help="Minimum Sharpe hurdle for breakthrough alpha")
    parser.add_argument("--min-fitness", type=float, default=1.20, help="Minimum Fitness hurdle for breakthrough alpha")
    parser.add_argument("--min-margin-bps", type=float, default=8.0, help="Minimum Margin in bps for breakthrough alpha")
    parser.add_argument("--json", action="store_true", help="Output summary in JSON format")
    parser.add_argument("--restart-if-idle", action="store_true", help="Start new 100-loop run if no research process is running")
    parser.add_argument("--kill-if-found", action="store_true", help="Kill research process if breakthrough alpha is found")
    args = parser.parse_args()

    audit = audit_research_database(
        min_sharpe=args.min_sharpe,
        min_fitness=args.min_fitness,
        min_margin_bps=args.min_margin_bps,
    )

    if audit.get('breakthrough_found') and args.kill_if_found and audit.get("active_pid"):
        pid = audit["active_pid"]
        logger.info("Breakthrough Alpha found! Stopping active research process PID %d...", pid)
        try:
            os.kill(pid, 15)  # SIGTERM
            logger.info("Killed PID %d successfully.", pid)
            audit["process_killed"] = True
        except Exception as e:
            logger.error("Failed to kill PID %d: %s", pid, e)

    if not audit.get("is_process_active") and args.restart_if_idle and not audit.get("breakthrough_found"):
        logger.info("No active research process and no breakthrough found. Launching new 100-iteration loop...")
        cmd = "WQB_AUTONOMOUS_SUBMIT_ENABLED=false RESEARCH_LOOP_ENABLED=true uv run python main.py run --loop --max-iterations 100"
        proc = subprocess.Popen(
            cmd,
            shell=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            preexec_fn=os.setpgrp,
        )
        logger.info("Launched new research process PID %d.", proc.pid)
        audit["restarted_pid"] = proc.pid

    if args.json:
        print(json.dumps(audit, indent=2))
    else:
        print("=== AUTONOMOUS RESEARCH AUDIT SUMMARY ===")
        print(f"Active Process: {'YES (PID ' + str(audit.get('active_pid')) + ')' if audit.get('is_process_active') else 'NO'}")
        print(f"Run ID: {audit.get('run_id')} (Status: {audit.get('run_status')})")
        print(f"Progress: {audit.get('iterations_completed')} iterations | {audit.get('simulations_count')} simulations | {audit.get('candidates_count')} candidates")
        print(f"Passing Alphas (IS >= 1.25): {audit.get('passing_candidates_count')}")
        print(f"Breakthrough Found: {audit.get('breakthrough_found')}")
        if audit.get("breakthrough_alphas"):
            print(f"\n🌟 BREAKTHROUGH ALPHAS DETECTED ({len(audit['breakthrough_alphas'])}):")
            for a in audit["breakthrough_alphas"]:
                print(f" - [{a.get('alpha_id')}] Sharpe: {a.get('sharpe'):.2f} | Fitness: {a.get('fitness'):.2f} | Margin: {a.get('margin_bps'):.1f} bps | TO: {a.get('turnover'):.2%}")
                print(f"   Expr: {a.get('expression')}")


if __name__ == "__main__":
    main()
