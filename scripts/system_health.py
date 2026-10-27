#!/usr/bin/env python3
"""CLI script to inspect system gates, safety switches, quota counters, active leases, and run health."""

from __future__ import annotations

import argparse
import json
import sys
from datetime import timezone
from pathlib import Path
from typing import Any

# Ensure src is on Python path
repo_root = Path(__file__).resolve().parent.parent
if str(repo_root / "src") not in sys.path:
    sys.path.insert(0, str(repo_root / "src"))

from sqlalchemy import func, select  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from brain_research.config import load_settings  # noqa: E402
from brain_research.persistence.models import (  # noqa: E402
    QuotaCounterRecord,
    RunLeaseRecord,
    RunRecord,
)
from brain_research.persistence.runtime import (
    EmergencyStop,
    PauseControl,
    PolicyApproval,
    utc_now,
)
from brain_research.persistence.runtime_support import create_runtime_engine


def get_system_health() -> dict[str, Any]:
    """Inspect system health, circuit breaker switches, daily quotas, and run leases.

    Returns:
        Structured system health status dictionary.
    """
    settings = load_settings()
    engine = create_runtime_engine(settings)

    stop_control = EmergencyStop(settings.emergency_stop_path)
    pause_control = PauseControl(settings.pause_path)
    policy_approval = PolicyApproval(settings.policy_approval_path)

    now = utc_now()
    today_str = now.date().isoformat()

    is_emergency_stop = stop_control.is_set()
    is_paused = pause_control.is_set()
    is_approved = policy_approval.is_approved()

    if is_emergency_stop:
        overall_status = "EMERGENCY_STOPPED"
    elif is_paused:
        overall_status = "PAUSED"
    else:
        overall_status = "HEALTHY"

    with Session(engine) as session:
        # 1. Quota Counters today
        quota_rows = session.execute(
            select(QuotaCounterRecord).where(QuotaCounterRecord.quota_day == today_str)
        ).scalars().all()

        quotas_dict: dict[str, Any] = {}
        for q in quota_rows:
            limit = 0
            if "sim" in q.counter_key.lower():
                limit = settings.wqb_daily_simulation_limit
            elif "sub" in q.counter_key.lower():
                limit = settings.wqb_daily_submission_limit

            rem = max(0, limit - q.used) if limit > 0 else None
            quotas_dict[q.counter_key] = {
                "used": q.used,
                "limit": limit if limit > 0 else "unlimited",
                "remaining": rem,
                "updated_at": q.updated_at.isoformat() if q.updated_at else None,
            }

        # Ensure standard keys are present even if unrecorded today
        if "daily_simulations" not in quotas_dict and "simulation" not in quotas_dict:
            quotas_dict["simulation"] = {
                "used": 0,
                "limit": settings.wqb_daily_simulation_limit,
                "remaining": settings.wqb_daily_simulation_limit,
                "updated_at": None,
            }
        if "daily_submissions" not in quotas_dict and "submission" not in quotas_dict:
            quotas_dict["submission"] = {
                "used": 0,
                "limit": settings.wqb_daily_submission_limit,
                "remaining": settings.wqb_daily_submission_limit,
                "updated_at": None,
            }

        # 2. Run Leases
        all_leases = session.execute(select(RunLeaseRecord)).scalars().all()
        active_leases: list[dict[str, Any]] = []
        expired_count = 0

        for lease in all_leases:
            exp = lease.expires_at
            if exp.tzinfo is None:
                exp = exp.replace(tzinfo=timezone.utc)

            ttl_seconds = (exp - now).total_seconds()
            if ttl_seconds > 0:
                active_leases.append({
                    "run_id": lease.run_id,
                    "owner_id": lease.owner_id,
                    "expires_at": exp.isoformat(),
                    "ttl_seconds_remaining": round(ttl_seconds, 1),
                })
            else:
                expired_count += 1

        active_leases.sort(key=lambda x: x["ttl_seconds_remaining"], reverse=True)

        # 3. Database Runs Summary
        run_counts_raw = session.execute(
            select(RunRecord.status, func.count()).group_by(RunRecord.status)
        ).all()
        runs_summary = {status: count for status, count in run_counts_raw}

    # Redacted Database URL
    db_url_display = settings.database_url
    if "@" in db_url_display:
        prefix, rest = db_url_display.split("@", 1)
        scheme = prefix.split("://")[0] if "://" in prefix else "db"
        db_url_display = f"{scheme}://****@{rest}"

    return {
        "timestamp": now.isoformat(),
        "overall_status": overall_status,
        "switches": {
            "emergency_stop": {
                "set": is_emergency_stop,
                "path": str(settings.emergency_stop_path),
            },
            "pause_control": {
                "set": is_paused,
                "path": str(settings.pause_path),
            },
            "policy_approval": {
                "approved": is_approved,
                "path": str(settings.policy_approval_path),
            },
        },
        "safety_gates": {
            "autonomous_submit_enabled": settings.wqb_autonomous_submit_enabled,
            "submit_contract_verified": settings.wqb_submit_contract_verified,
            "daily_simulation_limit": settings.wqb_daily_simulation_limit,
            "daily_submission_limit": settings.wqb_daily_submission_limit,
            "database_url": db_url_display,
        },
        "quotas_today": {
            "date": today_str,
            "counters": quotas_dict,
        },
        "run_leases": {
            "active_leases": active_leases,
            "expired_leases_count": expired_count,
        },
        "run_status_summary": runs_summary,
    }


def print_system_health(data: dict[str, Any]) -> None:
    """Print human-readable system health report."""
    overall = data.get("overall_status", "UNKNOWN")
    switches = data.get("switches", {})
    gates = data.get("safety_gates", {})
    quotas = data.get("quotas_today", {})
    leases = data.get("run_leases", {})
    runs = data.get("run_status_summary", {})

    status_color = "HEALTHY"
    if overall == "EMERGENCY_STOPPED":
        status_color = "!!! EMERGENCY STOPPED !!!"
    elif overall == "PAUSED":
        status_color = "--- PAUSED ---"

    print("=" * 80)
    print("SYSTEM HEALTH & SAFETY CONTROL PLANE INSPECTOR")
    print(f"Timestamp:      {data.get('timestamp')}")
    print(f"Overall Status: {status_color}")
    print("=" * 80)

    print("CIRCUIT BREAKER SWITCHES:")
    stop_info = switches.get("emergency_stop", {})
    pause_info = switches.get("pause_control", {})
    appr_info = switches.get("policy_approval", {})

    print(f"  Emergency Stop Flag:  {'[SET - BLOCKED]' if stop_info.get('set') else '[CLEAR - OK]'} ({stop_info.get('path')})")
    print(f"  Pause Control Flag:   {'[PAUSED]' if pause_info.get('set') else '[ACTIVE]'} ({pause_info.get('path')})")
    print(f"  Policy Approval Flag: {'[APPROVED]' if appr_info.get('approved') else '[NOT APPROVED]'} ({appr_info.get('path')})")
    print("-" * 80)

    print("SAFETY GATES CONFIGURATION:")
    print(f"  WQB Autonomous Submit Enabled: {gates.get('autonomous_submit_enabled')}")
    print(f"  WQB Submit Contract Verified:  {gates.get('submit_contract_verified')}")
    print(f"  Daily Simulation Limit:        {gates.get('daily_simulation_limit')}")
    print(f"  Daily Submission Limit:        {gates.get('daily_submission_limit')}")
    print(f"  Database Storage Endpoint:     {gates.get('database_url')}")
    print("-" * 80)

    print(f"DAILY QUOTA COUNTERS ({quotas.get('date')}):")
    counters = quotas.get("counters", {})
    if not counters:
        print("  No quota records found for today.")
    else:
        for k, v in sorted(counters.items()):
            used = v.get("used", 0)
            lim = v.get("limit", "N/A")
            rem = v.get("remaining", "N/A")
            print(f"  - {k:<20}: Used={used} | Limit={lim} | Remaining={rem}")
    print("-" * 80)

    print("ACTIVE WORKER RUN LEASES:")
    act_leases = leases.get("active_leases", [])
    exp_cnt = leases.get("expired_leases_count", 0)

    if not act_leases:
        print(f"  No active leases currently held. (Expired leases pruned: {exp_cnt})")
    else:
        for i, lease_info in enumerate(act_leases, 1):
            print(f"  [{i}] Run ID: {lease_info['run_id']} | Owner: {lease_info['owner_id']} | TTL: {lease_info['ttl_seconds_remaining']}s remaining")
        if exp_cnt > 0:
            print(f"  ({exp_cnt} expired lease records present in database)")
    print("-" * 80)

    print("RESEARCH RUN DATABASE SUMMARY:")
    if not runs:
        print("  No run records in database.")
    else:
        runs_str = ", ".join(f"{st}: {cnt}" for st, cnt in sorted(runs.items()))
        print(f"  Run Status Breakdown: {runs_str}")

    print("=" * 80)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Inspect system gates, circuit breaker switches, daily quotas, active leases, and run health."
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Output raw JSON dict instead of human-readable text report.",
    )

    args = parser.parse_args()

    try:
        data = get_system_health()
    except Exception as exc:
        print(f"Error checking system health: {exc}", file=sys.stderr)
        return 1

    if args.json:
        print(json.dumps(data, indent=2, default=str))
    else:
        print_system_health(data)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
